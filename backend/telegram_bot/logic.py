"""
What every bot command does, independent of Telegram: a command, its arguments and who sent it go
in; the reply (and any message to another user, e.g. an approval) comes out.
backend/telegram_bot/app.py adapts this to python-telegram-bot and logs every query to audit_log.

The bot is a private-chat tool for the Lead RTO on site, with three jobs:
  progress   a quick summary of the sites still in progress (finished sites are left out)
  flags      the open flags from Supabase, and the workflow on them (acknowledge, dispute, defer,
             resolve), written back to Supabase and shown on the dashboard
  finance    the monthly contractor claim (Emma's monthly payment, see claim_service), which the
             RTO recommends for certification or questions; a QS certifies, nothing releases money
It does not post to groups.

Access: only Telegram ids in the lead_rtos table (active) can use it; everyone else gets a short
"not authorised" reply. Ids in LEAD_RTO_TELEGRAM_IDS are added to the table on first use.
"""
import datetime
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from backend.config import settings
from backend.services.claim_service import ClaimError, ClaimService
from backend.services.flag_service import FlagError, FlagService, Notice, actions_for
from backend.services.site_store import SiteStore
from backend.services.summary_service import NotFound, SummaryService
from backend.telegram_bot import formatting as fmt

HIDDEN_FLAG_TYPES = ("payment_mismatch",)     # the old per-week payment checks stay on the dashboard


class BotError(Exception):
    """A user-facing refusal or mistake; its text is sent back as the reply."""


class NotAuthorised(BotError):
    def __init__(self, user_id: int):
        super().__init__(f"⛔ Not authorised. This bot is for registered Lead RTOs only.\n"
                         f"Your Telegram ID: <code>{user_id}</code> (send it to the project admin to be added).")


@dataclass
class Sender:
    user_id: int
    name: str
    username: Optional[str]
    chat_id: int
    chat_type: str          # private | group | supergroup | channel

    @property
    def private(self) -> bool:
        return self.chat_type == "private"


Button = Tuple[str, str]          # (label, callback data: "<command> <args...>", at most 64 bytes)


@dataclass
class Outgoing:
    chat_id: int
    text: str
    site_id: Optional[str] = None
    buttons: List[List[Button]] = field(default_factory=list)


def notice_message(n: Notice) -> Outgoing:
    """A flag update for one Lead RTO, with a button that opens the flag."""
    return Outgoing(n.chat_id, fmt.flag_notice(n.site_name, n.flag, n.event), n.flag["site_id"],
                    buttons=[[("Open flag", f"view {n.flag['id']}")]])


AWAIT_SECONDS = 15 * 60            # how long a "type the reason / send a photo" prompt waits
ACTION_LABEL = {"acknowledge": "👍 Acknowledge", "dispute": "❌ Dispute", "defer": "⏸ Defer", "resolve": "✅ Resolve"}
# Button taps that continue a prompt instead of cancelling it
CONTINUES = ("nodval", "deferdate")


@dataclass
class Pending:
    """What the bot asked this user for: the next text, photo or button tap answers it."""
    kind: str                       # dispute_reason | dispute_value | defer_date | defer_reason | resolve | note
                                    # | claim_reason
    flag_id: Optional[int]
    site_id: Optional[str]
    data: dict
    deadline: float


@dataclass
class Result:
    reply: Optional[str]
    site_id: Optional[str] = None
    notify: List[Outgoing] = field(default_factory=list)
    buttons: List[List[Button]] = field(default_factory=list)   # rows of tap buttons under the reply


def lead_ids_from_env() -> List[int]:
    return [int(x) for x in re.findall(r"\d+", settings.LEAD_RTO_TELEGRAM_IDS or "")]


def _int(token: str, what: str) -> int:
    if not re.fullmatch(r"\d{1,4}", token or ""):
        raise BotError(f"{what} must be a number, e.g. 4.")
    return int(token)


class BotLogic:
    def __init__(self, store: SiteStore, summaries: SummaryService,
                 lead_ids: Optional[Sequence[int]] = None, today: Callable[[], datetime.date] = datetime.date.today,
                 claims: Optional[ClaimService] = None):
        self.store = store
        self.summaries = summaries
        self.lead_ids = list(lead_ids) if lead_ids is not None else lead_ids_from_env()
        self.today = today
        self.flag_service = FlagService(store)
        self.claims = claims or ClaimService(store)
        self.last_site: Dict[int, str] = {}   # user -> site last asked about (in memory; resets on restart)
        self.awaiting: Dict[int, Pending] = {}  # user -> what the bot asked them for

    # ---- who is asking ----------------------------------------------------------------------

    def user(self, s: Sender) -> Optional[dict]:
        """The whitelisted lead RTO, or None. Ids in LEAD_RTO_TELEGRAM_IDS are added on first use."""
        u = self.store.get_lead_rto(s.user_id)
        if u is None and s.user_id in self.lead_ids:
            u = self.store.add_lead_rto(s.user_id, s.name, added_by="LEAD_RTO_TELEGRAM_IDS")
        return u if u and u.get("active", True) else None

    def _require(self, s: Sender) -> dict:
        u = self.user(s)
        if u is None:
            raise NotAuthorised(s.user_id)
        return u

    def site_ids_for(self, u: dict) -> List[str]:
        known = [x["id"] for x in self.store.list_sites()]
        return [x for x in known if not u.get("site_ids") or x in u["site_ids"]]

    def resolve_site(self, s: Sender, u: dict, tokens: List[str]) -> Tuple[dict, List[str]]:
        """Site named in the arguments, else the site this user last asked about, else their only site."""
        sites = {x["id"]: x for x in self.store.list_sites()}
        allowed = self.site_ids_for(u)
        rest, named = [], None
        for t in tokens:
            if named is None and t.lower() in sites:
                named = t.lower()
            else:
                rest.append(t)
        if named is None and self.last_site.get(s.user_id) in allowed:
            named = self.last_site[s.user_id]
        if named is None and len(allowed) == 1:
            named = allowed[0]
        if named is None:
            raise BotError("Which site? Add one of: " + ", ".join(allowed) if allowed else "You have no sites yet.")
        if named not in allowed:
            raise BotError(f"You do not have access to '{fmt.e(named)}'.")
        self.last_site[s.user_id] = named
        return sites[named], rest

    def _week_of(self, site: dict, tokens: List[str], what: str = "Week") -> int:
        if tokens:
            return _int(tokens[0], what)
        progress = self.store.list_progress(site["id"])
        if not progress:
            raise BotError(f"{site['name']} has no measured weeks yet.")
        return progress[-1]["week"]

    def _summary(self, site_id: str, week: int) -> dict:
        try:
            return self.summaries.week(site_id, week)
        except NotFound as exc:
            raise BotError(str(exc))

    # ---- onboarding -------------------------------------------------------------------------

    def start(self, s: Sender) -> Result:
        r = self.menu(s)
        r.reply = f"👋 Hi {fmt.e(s.name)}.\n\n" + r.reply
        return r

    def menu(self, s: Sender) -> Result:
        """Step 1: the three things the bot does."""
        self._require(s)
        return Result(fmt.MENU_TEXT, buttons=[[b] for b in fmt.MENU])

    def _picker(self, s: Sender, u: dict, cmd: str) -> Optional[Result]:
        """Step 2: which site, for status / finance / flags. None when there is only one to choose."""
        every = sorted(self.summaries.sites(self.site_ids_for(u)), key=lambda x: x["name"])   # Zone 1, 2, 3, 4
        sites = [x for x in every if not self._finished(x)] if cmd == "status" else every
        if len(sites) == 1:
            return None
        counts = {x["id"]: len(self._flags(x["id"])) for x in sites} if cmd == "flags" else None
        label = (lambda x: f"🏗 {x['name']} ({counts[x['id']]})") if counts else (lambda x: f"🏗 {x['name']}")
        return Result(fmt.site_picker(cmd, sites, completed=len(every) - len(sites), open_flags=counts),
                      buttons=[[(label(x), f"{cmd} {x['id']}")] for x in sites] + [[("🏠 Menu", "menu")]])

    def _site_for(self, s: Sender, u: dict, cmd: str, args: List[str]):
        """The site for a menu item: named in the arguments, else picked (Result), else the only one."""
        if args:
            return self.resolve_site(s, u, args)
        pick = self._picker(s, u, cmd)
        if pick is not None:
            return pick
        every = self.summaries.sites(self.site_ids_for(u))
        only = [x for x in every if not self._finished(x)] if cmd == "status" else every
        return self.resolve_site(s, u, [only[0]["id"]])

    def _flags(self, site_id: str, zone_id: Optional[str] = None, week: Optional[int] = None) -> List[dict]:
        """Open flags the bot shows (payment checks are left to the dashboard)."""
        rows = self.store.list_flags(site_id, week=week)
        return [f for f in rows if f["type"] not in HIDDEN_FLAG_TYPES and (zone_id is None or f.get("zone_id") == zone_id)]

    def _zone(self, site: dict, token: str) -> dict:
        zones = {z["id"]: z for z in self.store.list_zones(site["id"])}
        num = re.sub(r"(?i)^(zone|z)", "", token)
        zid = token.lower() if token.lower() in zones else f"{site['id']}-z{num}"
        if zid not in zones:
            raise BotError(f"Unknown zone '{fmt.e(token)}'. Zones: " + ", ".join(z.split("-z")[-1] for z in zones))
        return zones[zid]

    # ---- buttons ----------------------------------------------------------------------------

    def _weeks(self, site_id: str) -> List[int]:
        return [p["week"] for p in self.store.list_progress(site_id)]

    def _prev_next(self, cmd: str, site_id: str, week: int) -> List[Button]:
        weeks = self._weeks(site_id)
        earlier = [w for w in weeks if w < week]
        later = [w for w in weeks if w > week]
        row = []
        if earlier:
            row.append((f"‹ Week {earlier[-1]}", f"{cmd} {site_id} {earlier[-1]}"))
        if later:
            row.append((f"Week {later[0]} ›", f"{cmd} {site_id} {later[0]}"))
        return row

    def _home_row(self, u: dict, site_id: str, overview: bool = True) -> List[Button]:
        """The last row of every screen: back to the site's status (inside Site status), and the menu."""
        return ([("‹ Site status", f"status {site_id}")] if overview else []) + [("🏠 Menu", "menu")]

    @staticmethod
    def _rows(*rows: List[Button]) -> List[List[Button]]:
        return [r for r in rows if r]

    # ---- queries ----------------------------------------------------------------------------

    @staticmethod
    def _finished(site: dict) -> bool:
        return bool(site["latest"]) and site["latest"]["progress_percent"] >= settings.ANOMALY_COMPLETE_PCT

    def sites(self, s: Sender) -> Result:
        """The sites still in progress (the Site status picker); finished sites are only counted."""
        u = self._require(s)
        return self._picker(s, u, "status") or self.status(s, [])

    def status(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        found = self._site_for(s, u, "status", args)
        if isinstance(found, Result):
            return found
        site, _ = found
        sid = site["id"]
        [overview] = self.summaries.sites([sid])
        flags = self._flags(sid)
        per_zone = {}
        for f in flags:
            per_zone[f.get("zone_id")] = per_zone.get(f.get("zone_id"), 0) + 1
        zone_taps = [(f"📍 {z['name']}" + (f" ({per_zone[z['id']]})" if per_zone.get(z["id"]) else ""), f"zone {sid} {z['id']}")
                     for z in self.store.list_zones(sid)]
        week_row = []
        if overview["latest"]:
            latest, first = overview["latest"]["week"], self._weeks(sid)[0]
            week_row = [(f"📅 Week {latest}", f"week {sid} {latest}")] \
                + ([(f"🔍 Week {first} → {latest}", f"compare {sid} {first} {latest}")] if first != latest else [])
        buttons = self._rows(*[zone_taps[i:i + 3] for i in range(0, len(zone_taps), 3)],
                             week_row, self._home_row(u, sid, overview=False))
        return Result(fmt.status(overview, flags), site_id=sid, buttons=buttons)

    def zone(self, s: Sender, args: List[str]) -> Result:
        """/zone civil 2: that zone's progress (if a camera covers it) and its open flags."""
        u = self._require(s)
        site, rest = self.resolve_site(s, u, args)
        if not rest:
            raise BotError("Which zone? e.g. /zone 2")
        z = self._zone(site, rest[0])
        readings = self.summaries.zone_readings(site["id"], z["camera_id"]) if z.get("camera_id") else []
        flags = self._flags(site["id"], zone_id=z["id"])
        taps = [(f"{fmt.flag_icon(f)} #{f['id']}", f"view {f['id']}") for f in flags[:9]]
        buttons = self._rows(*[taps[i:i + 3] for i in range(0, len(taps), 3)], self._home_row(u, site["id"]))
        return Result(fmt.zone_view(site["name"], z, readings, flags), site_id=site["id"], buttons=buttons)

    def week(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site, rest = self.resolve_site(s, u, args)
        sid, wk = site["id"], self._week_of(site, rest)
        summary = self._summary(sid, wk)
        summary = {**summary, "flags": [f for f in summary["flags"] if f["type"] not in HIDDEN_FLAG_TYPES]}
        buttons = self._rows(self._prev_next("week", sid, wk), self._home_row(u, sid))
        return Result(fmt.week_summary(summary), site_id=sid, buttons=buttons)

    def compare(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site, rest = self.resolve_site(s, u, args)
        weeks = self._weeks(site["id"])
        if len(weeks) < 2:
            raise BotError(f"{site['name']} needs at least two measured weeks to compare.")
        first, latest = weeks[0], weeks[-1]
        if not rest:                                   # /compare        -> whole project so far
            a, b = first, latest
        elif len(rest) == 1:                           # /compare 4      -> week 4 up to the latest
            a = _int(rest[0], "Week")
            b = latest if a != latest else weeks[-2]
        else:                                          # /compare 2 6
            a, b = _int(rest[0], "Week a"), _int(rest[1], "Week b")
        a, b = sorted((a, b))
        if a == b:
            raise BotError("Pick two different weeks, e.g. /compare 2 6.")
        sa, sb = self._summary(site["id"], a), self._summary(site["id"], b)
        flags = [f for f in self._flags(site["id"]) if f.get("week") and a < f["week"] <= b]
        sid = site["id"]
        quick = [(label, f"compare {sid} {x} {y}") for label, x, y in
                 (("Last week", weeks[-2], latest), ("Whole project", first, latest)) if (x, y) != (a, b)]
        buttons = self._rows([(f"📅 Week {a}", f"week {sid} {a}"), (f"📅 Week {b}", f"week {sid} {b}")],
                             quick, self._home_row(u, sid))
        return Result(fmt.compare(site["name"], sa, sb, flags), site_id=sid, buttons=buttons)

    def flags(self, s: Sender, args: List[str]) -> Result:
        """/flags [site] [zone 2 | week number | done]."""
        u = self._require(s)
        found = self._site_for(s, u, "flags", args)
        if isinstance(found, Result):
            return found
        site, rest = found
        sid = site["id"]
        if rest and re.match(r"(?i)^(z|zone)\d*$", rest[0]):
            token = rest[0] + (rest[1] if re.fullmatch(r"(?i)zone", rest[0]) and len(rest) > 1 else "")
            return self.zone(s, [sid, token])
        if rest and rest[0].lower() in ("done", "resolved"):
            done = [f for f in self.store.list_flags(sid, include_resolved=True)
                    if f["resolved"] and f["type"] not in HIDDEN_FLAG_TYPES]
            done.sort(key=lambda f: str(f.get("resolved_at") or ""), reverse=True)
            buttons = self._rows(*[[(f"✅ #{f['id']}", f"view {f['id']}") for f in done[i:i + 3]]
                                   for i in range(0, min(len(done), 6), 3)],
                                 [("‹ Open flags", f"flags {sid}")] + self._home_row(u, sid, overview=False))
            return Result(fmt.resolved_list(site["name"], done), site_id=sid, buttons=buttons)
        week = _int(rest[0], "Week") if rest else None
        rows = self._flags(sid, week=week)
        taps = [(f"{fmt.flag_icon(f)} #{f['id']}", f"view {f['id']}") for f in rows[:9]]
        buttons = self._rows(*[taps[i:i + 3] for i in range(0, len(taps), 3)],
                             ([("All weeks", f"flags {sid}")] if week is not None else [])
                             + [("✅ Resolved ones", f"flags {sid} done")],
                             self._home_row(u, sid, overview=False))
        return Result(fmt.flags_list(site["name"], rows, week), site_id=sid, buttons=buttons)

    # ---- the flag workflow: acknowledge, dispute, defer, resolve, notes and photos -----------

    def _flag_for(self, s: Sender, u: dict, token: Optional[str]) -> dict:
        flag_id = _int((token or "").lstrip("#"), "Flag number")
        try:
            flag = self.flag_service.get(None, flag_id)
        except FlagError as exc:
            raise BotError(str(exc))
        if flag["site_id"] not in self.site_ids_for(u):
            raise BotError(f"There is no flag #{flag_id}.")      # not revealing other sites' flags
        self.last_site[s.user_id] = flag["site_id"]
        return flag

    def _start(self, s: Sender, args: List[str]) -> Tuple[dict, dict]:
        u = self._require(s)
        return u, self._flag_for(s, u, args[0] if args else None)

    def view(self, s: Sender, args: List[str]) -> Result:
        u, flag = self._start(s, args)
        return self._card(u, flag)

    def _card(self, u: dict, flag: dict, header: str = "") -> Result:
        sid, fid = flag["site_id"], flag["id"]
        site = self.store.get_site(sid)
        zones = {z["id"]: z["name"] for z in self.store.list_zones(sid)}
        text = fmt.flag_card(site["name"], flag, zones.get(flag.get("zone_id")), self.flag_service.creator_name(flag),
                             self.flag_service.events(flag), self.flag_service.photo_count(flag))
        acts = [(ACTION_LABEL[a], f"{a} {fid}") for a in actions_for(flag["status"]) if a in ACTION_LABEL]
        back = ([(f"‹ {zones[flag['zone_id']]}", f"zone {sid} {flag['zone_id']}")] if flag.get("zone_id") in zones
                else [("‹ Flags", f"flags {sid}")])
        taps = acts + [("📷 Photo / note", f"addto {fid}")]
        buttons = self._rows(*[taps[i:i + 2] for i in range(0, len(taps), 2)],
                             back + self._home_row(u, sid, overview=False))
        return Result(header + text, site_id=sid, buttons=buttons)

    def _check(self, flag: dict, action: str) -> None:
        if action not in actions_for(flag["status"]):
            raise BotError(f"#{flag['id']} is {flag['status']}, so it cannot be {fmt.DONE[action].split(' ', 1)[1].lower()} now.")

    def _act(self, s: Sender, u: dict, flag: dict, action: str, **kw) -> Result:
        try:
            out = self.flag_service.act(flag, action, u["name"] or s.name, "telegram", telegram_user_id=s.user_id,
                                        today=self.today(), **kw)
        except FlagError as exc:
            raise BotError(str(exc))
        told = len(out.notices)
        header = "✔️ <i>Saved to the dashboard" + (f", {told} other Lead RTO{'s' if told != 1 else ''} told" if told else "") \
            + "</i>\n\n"
        r = self._card(u, out.flag, header)
        r.notify = [notice_message(n) for n in out.notices]
        return r

    def _ask(self, s: Sender, kind: str, flag: Optional[dict], text: str, rows=(), site_id: Optional[str] = None,
             **data) -> Result:
        sid = flag["site_id"] if flag else site_id
        self.awaiting[s.user_id] = Pending(kind, flag["id"] if flag else None, sid, data, time.time() + AWAIT_SECONDS)
        cancel = [("Cancel", f"view {flag['id']}" if flag else "cancel")]
        return Result(text, site_id=sid, buttons=self._rows(*rows, cancel))

    def acknowledge(self, s: Sender, args: List[str]) -> Result:
        u, flag = self._start(s, args)
        return self._act(s, u, flag, "acknowledge", reason=" ".join(args[1:]) or None)

    def dispute(self, s: Sender, args: List[str]) -> Result:
        u, flag = self._start(s, args)
        self._check(flag, "dispute")
        reason = " ".join(args[1:]).strip()
        if reason:                                      # /dispute 12 truck hid the cleared area
            return self._ask_value(s, flag, reason)
        return self._ask(s, "dispute_reason", flag, fmt.ask_dispute_reason(flag))

    def _ask_value(self, s: Sender, flag: dict, reason: str) -> Result:
        return self._ask(s, "dispute_value", flag, fmt.ask_dispute_value(flag),
                         [[("No corrected value", f"nodval {flag['id']}")]], reason=reason)

    def no_value(self, s: Sender, args: List[str]) -> Result:
        u, flag = self._start(s, args)
        p = self._pending(s, flag, "dispute_value")
        self.awaiting.pop(s.user_id, None)
        return self._act(s, u, flag, "dispute", reason=p.data["reason"])

    def defer(self, s: Sender, args: List[str]) -> Result:
        u, flag = self._start(s, args)
        self._check(flag, "defer")
        today = self.today()
        quick = [(f"+{d} days", f"deferdate {flag['id']} {(today + datetime.timedelta(days=d)).isoformat()}")
                 for d in (3, 7, 10, 14)]
        return self._ask(s, "defer_date", flag, fmt.ask_defer_date(flag), [quick[:2], quick[2:]])

    def defer_date(self, s: Sender, args: List[str]) -> Result:
        u, flag = self._start(s, args)
        self._pending(s, flag, "defer_date")
        return self._ask_defer_reason(s, flag, self._parse_date(" ".join(args[1:])))

    def _ask_defer_reason(self, s: Sender, flag: dict, until: datetime.date) -> Result:
        if until < self.today():
            raise BotError("The expected date cannot be in the past. Pick another date.")
        return self._ask(s, "defer_reason", flag, fmt.ask_defer_reason(flag, until.isoformat()), until=until.isoformat())

    def resolve(self, s: Sender, args: List[str]) -> Result:
        u, flag = self._start(s, args)
        self._check(flag, "resolve")
        note, photos = " ".join(args[1:]).strip(), self.flag_service.photo_count(flag)
        if note and photos:                             # /resolve 12 stockpile removed (photo sent earlier)
            return self._act(s, u, flag, "resolve", reason=note)
        return self._ask(s, "resolve", flag, fmt.ask_resolve(flag, photos), note=note or None)

    def add_to(self, s: Sender, args: List[str]) -> Result:
        u, flag = self._start(s, args)
        note = " ".join(args[1:]).strip()
        if note:                                        # /note 12 contractor says Friday
            return self._act(s, u, flag, "note", reason=note)
        return self._ask(s, "note", flag, fmt.ask_addto(flag))

    # ---- what the user sends after a prompt ----------------------------------------------

    def _pending(self, s: Sender, flag: Optional[dict] = None, kind: Optional[str] = None) -> Pending:
        p = self.awaiting.get(s.user_id)
        if p is None or p.deadline < time.time() or (kind and p.kind != kind) \
                or (flag is not None and p.flag_id != flag["id"]):
            raise BotError("That button has expired. Open the flag again.")
        return p

    def _parse_date(self, text: str) -> datetime.date:
        t, today = text.strip().lower(), self.today()
        m = re.fullmatch(r"(\d{1,3})\s*(d|day|days|w|wk|week|weeks)", t)
        if m:
            n = int(m.group(1)) * (7 if m.group(2).startswith("w") else 1)
            return today + datetime.timedelta(days=n)
        for f in ("%Y-%m-%d", "%d %b %Y", "%d %B %Y", "%d/%m/%Y"):
            try:
                return datetime.datetime.strptime(text.strip(), f).date()
            except ValueError:
                pass
        for f in ("%d %b", "%d %B", "%d/%m"):
            try:
                d = datetime.datetime.strptime(text.strip(), f).date().replace(year=today.year)
                return d if d >= today else d.replace(year=today.year + 1)
            except ValueError:
                pass
        raise BotError("I couldn't read that date. Try 15 Dec, 2026-12-15 or 10 days.")

    def take_text(self, s: Sender, text: str) -> Optional[Result]:
        """If the bot asked this user for something, their message answers it. None otherwise."""
        p = self.awaiting.pop(s.user_id, None)
        if p is None or p.deadline < time.time():
            return None
        text = text.strip()
        try:
            u = self._require(s)
            flag = self._flag_for(s, u, str(p.flag_id)) if p.flag_id else None
            if p.kind == "dispute_reason":
                return self._ask_value(s, flag, text)
            if p.kind == "dispute_value":
                m = re.fullmatch(r"(\d{1,3}(?:\.\d+)?)\s*%?", text)
                if not m:
                    raise BotError("Type just a number between 0 and 100, e.g. 35, or tap No corrected value.")
                return self._act(s, u, flag, "dispute", reason=p.data["reason"], corrected_value=float(m.group(1)))
            if p.kind == "defer_date":
                return self._ask_defer_reason(s, flag, self._parse_date(text))
            if p.kind == "defer_reason":
                return self._act(s, u, flag, "defer", reason=text, deferred_until=p.data["until"])
            if p.kind == "resolve":
                if self.flag_service.photo_count(flag) < 1:
                    raise BotError("Send a photo of the fixed area first 📷 (resolving needs at least one).")
                return self._act(s, u, flag, "resolve", reason=text)
            if p.kind == "note":
                return self._act(s, u, flag, "note", reason=text)
            if p.kind == "claim_reason":
                site, _ = self.resolve_site(s, u, [p.site_id])
                return self._review(s, u, site, p.data["month"], "questioned", text)
            raise BotError("Tap one of the buttons above first.")
        except BotError as exc:
            if not isinstance(exc, NotAuthorised):          # let them try again
                p.deadline = time.time() + AWAIT_SECONDS
                self.awaiting[s.user_id] = p
            return Result(f"⚠️ {exc}")

    def take_photo(self, s: Sender, data: bytes, caption: Optional[str] = None,
                   file_id: Optional[str] = None) -> Result:
        """A photo without a /flag caption: evidence for the flag being worked on. Photos are only kept on flags."""
        try:
            u = self._require(s)
        except NotAuthorised as exc:
            return Result(str(exc))
        p = self.awaiting.get(s.user_id)
        if p is not None and p.deadline < time.time():
            p = None
        try:
            if p is not None and p.flag_id and p.kind in ("resolve", "note"):
                flag = self._flag_for(s, u, str(p.flag_id))
                self._store_photo(s, u, data, file_id, flag=flag, note=caption if p.kind == "note" else None)
                n = self.flag_service.photo_count(flag)
                if p.kind == "resolve":
                    note = (caption or "").strip() or p.data.get("note")
                    if note:
                        self.awaiting.pop(s.user_id, None)
                        return self._act(s, u, flag, "resolve", reason=note)
                    return Result(fmt.photo_saved_for_resolve(flag, n), site_id=flag["site_id"],
                                  buttons=[[("Cancel", f"view {flag['id']}")]])
                return Result(fmt.photo_saved_for_note(flag, n), site_id=flag["site_id"],
                              buttons=[[("Done", f"view {flag['id']}")]])
            return Result(fmt.loose_photo())
        except BotError as exc:
            return Result(f"⚠️ {exc}")

    def _store_photo(self, s: Sender, u: dict, data: bytes, file_id: Optional[str], **kw) -> dict:
        try:
            return self.flag_service.add_photo(kw.pop("site_id", None), data, u["name"] or s.name, "telegram",
                                               telegram_user_id=s.user_id, telegram_file_id=file_id, **kw)
        except FlagError as exc:
            raise BotError(str(exc))
        except Exception as exc:
            if "duplicate" in str(exc).lower() or "23505" in str(exc):
                raise BotError("That photo is already saved.")
            raise BotError(f"The photo could not be stored ({fmt.e(type(exc).__name__)}). Nothing was saved; "
                           "send it again.")

    # ---- finance: the monthly claim, recommended or questioned by the RTO -------------------

    def _claim(self, site_id: str, month: Optional[str] = None):
        if month is not None and not re.fullmatch(r"\d{4}-\d{2}", month):
            raise BotError("Month must look like 2026-12.")
        try:
            return self.claims.claim(site_id, month)
        except ClaimError as exc:
            raise BotError(str(exc))

    def _claim_card(self, u: dict, site: dict, c, header: str = "") -> Result:
        sid, i = site["id"], c.months.index(c.month)
        nav = ([(f"‹ {fmt.month_short(c.months[i - 1])}", f"finance {sid} {c.months[i - 1]}")] if i > 0 else []) \
            + ([(f"{fmt.month_short(c.months[i + 1])} ›", f"finance {sid} {c.months[i + 1]}")] if i + 1 < len(c.months) else [])
        decided = c.review["decision"] if c.review and not c.changed_since_review else None
        acts = ([("✅ Recommend", f"claimok {sid} {c.month}")] if decided != "recommended" else []) \
            + ([("❓ Question", f"claimq {sid} {c.month}")] if decided != "questioned" else [])
        return Result(header + fmt.claim_card(site["name"], c), site_id=sid,
                      buttons=self._rows(acts, nav, self._home_row(u, sid, overview=False)))

    def finance(self, s: Sender, args: List[str]) -> Result:
        """/finance [site] [YYYY-MM]: the monthly claim, the latest month by default."""
        u = self._require(s)
        found = self._site_for(s, u, "finance", args)
        if isinstance(found, Result):
            return found
        site, rest = found
        return self._claim_card(u, site, self._claim(site["id"], rest[0] if rest else None))

    def _site_month(self, s: Sender, u: dict, args: List[str]) -> Tuple[dict, str]:
        if len(args) < 2:
            raise BotError("That button has expired. Open /finance again.")
        site, _ = self.resolve_site(s, u, [args[0]])
        return site, args[1]

    def claim_recommend(self, s: Sender, args: List[str]) -> Result:
        """First tap asks to confirm (showing the amount); the 'yes' tap records it."""
        u = self._require(s)
        site, month = self._site_month(s, u, args)
        c = self._claim(site["id"], month)
        if args[2:3] != ["yes"]:
            return Result(fmt.ask_recommend(site["name"], c), site_id=site["id"],
                          buttons=[[("✅ Yes, recommend", f"claimok {site['id']} {month} yes"),
                                    ("Cancel", f"finance {site['id']} {month}")]])
        return self._review(s, u, site, month, "recommended")

    def claim_question(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site, month = self._site_month(s, u, args)
        c = self._claim(site["id"], month)
        reason = " ".join(args[2:]).strip()
        if reason:                                      # /claimq huntington 2026-12 slab not poured
            return self._review(s, u, site, month, "questioned", reason)
        self.awaiting[s.user_id] = Pending("claim_reason", None, site["id"], {"month": month}, time.time() + AWAIT_SECONDS)
        return Result(fmt.ask_claim_question(site["name"], c), site_id=site["id"],
                      buttons=[[("Cancel", f"finance {site['id']} {month}")]])

    def _review(self, s: Sender, u: dict, site: dict, month: str, decision: str, reason: Optional[str] = None) -> Result:
        try:
            c = self.claims.review(site["id"], month, decision, u["name"] or s.name, "telegram", reason=reason,
                                   telegram_user_id=s.user_id)
        except ClaimError as exc:
            raise BotError(str(exc))
        others = [x for x in self.store.list_lead_rtos(site["id"]) if x["telegram_user_id"] != s.user_id]
        told = len(others)
        header = "✔️ <i>Saved to the dashboard" + (f", {told} other Lead RTO{'s' if told != 1 else ''} told" if told else "") \
            + "</i>\n\n"
        r = self._claim_card(u, site, c, header)
        r.notify = [Outgoing(x["telegram_user_id"], fmt.claim_notice(site["name"], c), site["id"],
                             buttons=[[("💰 Open claim", f"finance {site['id']} {month}")]]) for x in others]
        return r

    # ---- on-site reports: a new flag raised by the Lead RTO --------------------------------

    def flag(self, s: Sender, args: List[str], photo: Optional[bytes] = None, photo_id: Optional[str] = None) -> Result:
        u = self._require(s)
        site, rest = self.resolve_site(s, u, args)
        if len(rest) < 2:
            raise BotError("Usage: /flag &lt;zone&gt; &lt;message&gt; (send a photo with this as its caption to attach it)")
        zone = self._zone(site, rest[0])
        message = " ".join(rest[1:])
        flag = self.store.add_flag({"site_id": site["id"], "zone_id": zone["id"], "type": "site_report",
                                    "severity": "warning", "source": "telegram", "created_by": s.user_id,
                                    "message": message})
        stored = ""
        if photo is not None:
            try:
                self._store_photo(s, u, photo, photo_id, flag=flag)
                stored = " 📷"
            except BotError as exc:
                stored = f"\n⚠️ {exc}"
        _, notices = self.flag_service.reported(flag, s.user_id, u["name"] or s.name)
        told = f" and {len(notices)} other Lead RTO{'s' if len(notices) != 1 else ''}" if notices else ""
        return Result(f"📍 <b>Report #{flag['id']} saved</b>{stored}\n"
                      f"{fmt.e(site['name'])} · {fmt.e(zone['name'])}\n<i>{fmt.e(message)}</i>\n\n"
                      f"Sent to the dashboard{told}.", site_id=site["id"],
                      notify=[notice_message(n) for n in notices],
                      buttons=[[("Open report", f"view {flag['id']}"), ("🚩 Flags", f"flags {site['id']}")]])

    # ---- free text --------------------------------------------------------------------------

    def site_for_question(self, s: Sender, text: str) -> Tuple[dict, dict]:
        u = self._require(s)
        words = re.findall(r"[a-z0-9_]+", text.lower())
        site, _ = self.resolve_site(s, u, words)
        return u, site

    def handle(self, s: Sender, command: str, args: List[str], photo: Optional[bytes] = None,
               photo_id: Optional[str] = None) -> Result:
        table = {
            "start": lambda: self.start(s), "menu": lambda: self.menu(s),
            "help": lambda: Result(fmt.HELP, buttons=[[("🏠 Menu", "menu")]]),
            "sites": lambda: self.sites(s), "status": lambda: self.status(s, args),
            "week": lambda: self.week(s, args), "compare": lambda: self.compare(s, args),
            "flags": lambda: self.flags(s, args), "zone": lambda: self.zone(s, args),
            "flag": lambda: self.flag(s, args, photo, photo_id), "view": lambda: self.view(s, args),
            "acknowledge": lambda: self.acknowledge(s, args), "ack": lambda: self.acknowledge(s, args),
            "dispute": lambda: self.dispute(s, args), "nodval": lambda: self.no_value(s, args),
            "defer": lambda: self.defer(s, args), "deferdate": lambda: self.defer_date(s, args),
            "resolve": lambda: self.resolve(s, args),
            "note": lambda: self.add_to(s, args), "addto": lambda: self.add_to(s, args),
            "finance": lambda: self.finance(s, args), "claim": lambda: self.finance(s, args),
            "claimok": lambda: self.claim_recommend(s, args), "claimq": lambda: self.claim_question(s, args),
            "cancel": lambda: Result("OK, cancelled."),
        }
        if command not in CONTINUES:
            self.awaiting.pop(s.user_id, None)    # any other command ends a prompt
        fn = table.get(command)
        try:
            if command != "help":
                self._require(s)                  # strangers only ever get "not authorised"
            if fn is None:
                return Result(f"Unknown command /{fmt.e(command)}. /help lists the commands.")
            return fn()
        except NotAuthorised as exc:
            return Result(str(exc))
        except BotError as exc:
            return Result(f"⚠️ {exc}")
