"""
What every bot command does, independent of Telegram: a command, its arguments and who sent it go
in; the reply (and any message to another user, e.g. an approval) comes out.
backend/telegram_bot/app.py adapts this to python-telegram-bot and logs every query to audit_log.

The bot is a private-chat tool for the Lead RTO on site: it answers questions about site and zone
progress, AI confidence and flags from the stored measurements, and it carries the flag workflow,
which the dashboard shows too. It has no payment features and does not post to groups.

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
from backend.services.flag_service import FlagError, FlagService, Notice
from backend.services.site_store import SiteStore
from backend.services.summary_service import NotFound, SummaryService
from backend.telegram_bot import formatting as fmt

HIDDEN_FLAG_TYPES = ("payment_mismatch",)     # payment checks stay on the dashboard, not in the bot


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
    """A flag update for one RTO, with a button that opens the flag."""
    return Outgoing(n.chat_id, fmt.flag_notice(n.site_name, n.flag, n.update), n.flag["site_id"],
                    buttons=[[("Open flag", f"view {n.flag['id']}")]])


AWAIT_SECONDS = 15 * 60            # how long "type your note" waits for the next message
VERB = {"resolve": "resolved", "reopen": "reopened", "note": "comment"}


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


def default_photo_saver(site_id: str, name: str, data: bytes) -> str:
    """Store a report photo in the media bucket; returns its /media URL."""
    from backend.services import media_store
    path = Path(settings.SCRATCH_DIR) / "reports" / site_id / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    media_store.upload(path)
    return f"/media/reports/{site_id}/{name}"


class BotLogic:
    def __init__(self, store: SiteStore, summaries: SummaryService,
                 lead_ids: Optional[Sequence[int]] = None,
                 photo_saver: Callable[[str, str, bytes], str] = default_photo_saver):
        self.store = store
        self.summaries = summaries
        self.lead_ids = list(lead_ids) if lead_ids is not None else lead_ids_from_env()
        self.save_photo = photo_saver
        self.flag_service = FlagService(store)
        self.last_site: Dict[int, str] = {}   # user -> site last asked about (in memory; resets on restart)
        # user -> (verb, flag id, deadline): the next plain message is that flag's note
        self.awaiting: Dict[int, Tuple[str, int, float]] = {}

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
        self._require(s)
        r = self.sites(s)
        r.reply = f"👋 Hi {fmt.e(s.name)}.\n\n" + r.reply
        return r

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
        row = [("🏗 Overview", f"status {site_id}")] if overview else []
        if len(self.site_ids_for(u)) > 1:
            row.append(("🗂 All sites", "sites"))
        return row

    @staticmethod
    def _rows(*rows: List[Button]) -> List[List[Button]]:
        return [r for r in rows if r]

    # ---- queries ----------------------------------------------------------------------------

    def sites(self, s: Sender) -> Result:
        u = self._require(s)
        sites = self.summaries.sites(self.site_ids_for(u))
        return Result(fmt.sites_list(sites), buttons=[[(f"🏗 {x['name']}", f"status {x['id']}")] for x in sites])

    def status(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site, _ = self.resolve_site(s, u, args)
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
        buttons = self._rows([(f"🚩 All flags ({len(flags)})", f"flags {sid}")],
                             *[zone_taps[i:i + 3] for i in range(0, len(zone_taps), 3)],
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
        buttons = self._rows(self._prev_next("week", sid, wk), [("🚩 Flags this week", f"flags {sid} {wk}")],
                             self._home_row(u, sid))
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
        site, rest = self.resolve_site(s, u, args)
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
                                 [("🚩 Open flags", f"flags {sid}")] + self._home_row(u, sid))
            return Result(fmt.resolved_list(site["name"], done), site_id=sid, buttons=buttons)
        week = _int(rest[0], "Week") if rest else None
        rows = self._flags(sid, week=week)
        taps = [(f"{fmt.flag_icon(f)} #{f['id']}", f"view {f['id']}") for f in rows[:9]]
        buttons = self._rows(*[taps[i:i + 3] for i in range(0, len(taps), 3)],
                             ([("All weeks", f"flags {sid}")] if week is not None else [])
                             + [("✅ Resolved", f"flags {sid} done")],
                             self._home_row(u, sid))
        return Result(fmt.flags_list(site["name"], rows, week), site_id=sid, buttons=buttons)

    # ---- the flag conversation: view, resolve, reopen, note ---------------------------------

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

    def view(self, s: Sender, args: List[str], header: str = "") -> Result:
        u = self._require(s)
        flag = self._flag_for(s, u, args[0] if args else None)
        return self._card(u, flag, header)

    def _card(self, u: dict, flag: dict, header: str = "") -> Result:
        sid, fid = flag["site_id"], flag["id"]
        site = self.store.get_site(sid)
        zones = {z["id"]: z["name"] for z in self.store.list_zones(sid)}
        text = fmt.flag_card(site["name"], flag, zones.get(flag.get("zone_id")),
                             self.flag_service.creator_name(flag), self.flag_service.thread(flag))
        act = [("↩️ Reopen", f"reopen {fid}")] if flag["resolved"] else [("✅ Resolve", f"resolve {fid}")]
        buttons = self._rows(act + [("💬 Note", f"note {fid}")],
                             [("‹ Flags", f"flags {sid}")] + self._home_row(u, sid))
        return Result(header + text, site_id=sid, buttons=buttons)

    def flag_action(self, s: Sender, verb: str, args: List[str]) -> Result:
        """/resolve 12 [note], /reopen 12 [note], /note 12 text. With no note, ask for one."""
        u = self._require(s)
        if not args:
            raise BotError(f"Usage: /{verb} &lt;flag number&gt; &lt;note&gt;, e.g. /{verb} 12 "
                           + ("checked the frames, truck parked" if verb != "reopen" else "still blocked"))
        flag = self._flag_for(s, u, args[0])
        note = " ".join(args[1:]).strip()
        if not note:                                    # ask, and take the next message as the note
            if verb == "resolve" and flag["resolved"] or verb == "reopen" and not flag["resolved"]:
                return self._card(u, flag, f"ℹ️ #{flag['id']} is already {'resolved' if flag['resolved'] else 'open'}.\n\n")
            self.awaiting[s.user_id] = (verb, flag["id"], time.time() + AWAIT_SECONDS)
            skip = {"resolve": "Resolve without a note", "reopen": "Reopen without a note"}.get(verb)
            buttons = self._rows([(f"✅ {skip}" if verb == "resolve" else f"↩️ {skip}", f"{verb} {flag['id']} -")]
                                 if skip else [], [("Cancel", f"view {flag['id']}")])
            return Result(fmt.ask_note(flag, VERB[verb]), site_id=flag["site_id"], buttons=buttons)
        return self._do(s, u, flag, verb, None if note == "-" else note)

    def _do(self, s: Sender, u: dict, flag: dict, verb: str, note: Optional[str]) -> Result:
        try:
            out = self.flag_service.act(flag, VERB[verb], u["name"] or s.name, "telegram", note,
                                        telegram_user_id=s.user_id)
        except FlagError as exc:
            raise BotError(str(exc))
        told = len(out.notices)
        done = {"resolve": "✅ Resolved", "reopen": "↩️ Reopened", "note": "💬 Note added"}[verb]
        header = f"{done}" + (f" · {told} other Lead RTO{'s' if told != 1 else ''} told" if told else "") \
            + " · on the dashboard now\n\n"
        r = self._card(u, out.flag, header)
        r.notify = [notice_message(n) for n in out.notices]
        return r

    def take_text(self, s: Sender, text: str) -> Optional[Result]:
        """If this user was asked for a note, use their message as it. None otherwise."""
        pending = self.awaiting.pop(s.user_id, None)
        if pending is None or pending[2] < time.time():
            return None
        verb, flag_id, _ = pending
        try:
            u = self._require(s)
            return self._do(s, u, self._flag_for(s, u, str(flag_id)), verb, text.strip())
        except BotError as exc:
            return Result(f"⚠️ {exc}")

    # ---- on-site reports (stored for the dashboard; the site's other RTOs are told) ---------

    def flag(self, s: Sender, args: List[str], photo: Optional[bytes] = None) -> Result:
        u = self._require(s)
        site, rest = self.resolve_site(s, u, args)
        if len(rest) < 2:
            raise BotError("Usage: /flag &lt;zone&gt; &lt;message&gt; (send a photo with this as its caption to attach it)")
        zone = self._zone(site, rest[0])
        zone_id = zone["id"]
        message = " ".join(rest[1:])
        photo_url = None
        if photo is not None:
            name = f"{datetime.datetime.now():%Y%m%d_%H%M%S}_{s.user_id}.jpg"
            try:
                photo_url = self.save_photo(site["id"], name, photo)
            except Exception as exc:
                raise BotError(f"The photo could not be stored ({fmt.e(type(exc).__name__)}: {fmt.e(str(exc)[:120])}). "
                               "Nothing was saved; send it again, or send the report without a photo.")
        flag = self.store.add_flag({"site_id": site["id"], "zone_id": zone_id, "type": "site_report",
                                    "severity": "warning", "source": "telegram", "created_by": s.user_id,
                                    "message": message, "photo_url": photo_url})
        _, notices = self.flag_service.reported(flag, s.user_id, u["name"] or s.name)
        told = f" and {len(notices)} other Lead RTO{'s' if len(notices) != 1 else ''}" if notices else ""
        return Result(f"📍 <b>Report #{flag['id']} saved</b>" + (" 📷" if photo_url else "") + "\n"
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

    def handle(self, s: Sender, command: str, args: List[str], photo: Optional[bytes] = None) -> Result:
        table = {
            "start": lambda: self.start(s), "help": lambda: Result(fmt.HELP),
            "sites": lambda: self.sites(s), "status": lambda: self.status(s, args),
            "week": lambda: self.week(s, args), "compare": lambda: self.compare(s, args),
            "flags": lambda: self.flags(s, args), "zone": lambda: self.zone(s, args),
            "flag": lambda: self.flag(s, args, photo), "view": lambda: self.view(s, args),
            "resolve": lambda: self.flag_action(s, "resolve", args),
            "reopen": lambda: self.flag_action(s, "reopen", args),
            "note": lambda: self.flag_action(s, "note", args),
            "cancel": lambda: Result("OK, cancelled."),
        }
        self.awaiting.pop(s.user_id, None)        # any command ends a "type your note" prompt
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
