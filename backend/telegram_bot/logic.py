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
from backend.services.site_check_service import SiteCheckError, SiteCheckService, metric_label
from backend.services.flag_service import FlagError, FlagService, Notice, actions_for
from backend.services.issue_service import IssueError, IssueService
from backend.services.site_store import SiteStore, is_demo_flag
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


AWAIT_SECONDS = 15 * 60            # how long a "type the reason" prompt waits
# The only actions on a flag in the bot, in button order. Each one shows on the dashboard's Insights.
ACTION_LABEL = {"resolve": "✅ Resolve", "defer": "⏸ Defer", "dispute": "❌ Dispute"}
# Button taps that continue a prompt instead of cancelling it
CONTINUES = ("deferdate", "checkval", "checksave", "issuezone", "reportsave")


@dataclass
class Pending:
    """What the bot asked this user for: the next text or button tap answers it."""
    kind: str                       # dispute_reason | defer_date | defer_reason | claim_reason | resolve_note
                                    # | check_value | check_reason | check_photo | check_confirm
                                    # | issue_zone | issue_comment | report_note | report_photo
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


_TIMELINE_CACHE: Dict[str, Tuple[float, Optional[set]]] = {}


def timeline_dates(site_id: str) -> Optional[set]:
    """Dates of the site's weekly checks on the dashboard timeline (GET /api/timeline), cached for a
    minute. None when the timeline cannot be read, so the bot then shows every flag."""
    hit = _TIMELINE_CACHE.get(site_id)
    if hit and hit[0] > time.time():
        return hit[1]
    try:
        from backend.services.zone_service import zone_service      # heavy (cv2, Gemini); loaded on first use
        dates = {m.date for m in zone_service.get_timeline(site_id, apply_checks=False).milestones}
    except Exception:
        dates = None
    _TIMELINE_CACHE[site_id] = (time.time() + 60, dates)
    return dates


SITE_TZ = datetime.timezone(datetime.timedelta(hours=8))      # Singapore


def demo_today() -> Optional[datetime.date]:
    """DEMO_TODAY from .env as a date, or None (use the real date)."""
    try:
        return datetime.date.fromisoformat(settings.DEMO_TODAY.strip()) if settings.DEMO_TODAY.strip() else None
    except ValueError:
        return None


def demo_now() -> Optional[str]:
    """With DEMO_TODAY set: now on that day (Singapore time), as the timestamp of what the bot writes, so every
    action in a demo carries the same date. None otherwise (the database stamps the real time)."""
    day = demo_today()
    if day is None:
        return None
    return datetime.datetime.combine(day, datetime.datetime.now(SITE_TZ).time(), SITE_TZ).isoformat()


def site_today() -> datetime.date:
    """Today on site: DEMO_TODAY when set, else the real date in Singapore."""
    return demo_today() or datetime.datetime.now(SITE_TZ).date()


def lead_ids_from_env() -> List[int]:
    return [int(x) for x in re.findall(r"\d+", settings.LEAD_RTO_TELEGRAM_IDS or "")]


def _int(token: str, what: str) -> int:
    if not re.fullmatch(r"\d{1,4}", token or ""):
        raise BotError(f"{what} must be a number, e.g. 4.")
    return int(token)


class BotLogic:
    def __init__(self, store: SiteStore, summaries: SummaryService,
                 lead_ids: Optional[Sequence[int]] = None, today: Callable[[], datetime.date] = site_today,
                 claims: Optional[ClaimService] = None,
                 timeline: Callable[[str], Optional[set]] = timeline_dates,
                 checks: Optional[SiteCheckService] = None, issues: Optional[IssueService] = None):
        self.store = store
        self.summaries = summaries
        self.lead_ids = list(lead_ids) if lead_ids is not None else lead_ids_from_env()
        self.today = today
        self.flag_service = FlagService(store)
        self.claims = claims or ClaimService(store)
        self.timeline = timeline
        self.checks = checks or SiteCheckService(store)
        self.issues = issues or IssueService(store)
        self.last_site: Dict[int, str] = {}   # user -> site last asked about (in memory; resets on restart)
        self.awaiting: Dict[int, Pending] = {}  # user -> what the bot asked them for

    # ---- who is asking ----------------------------------------------------------------------

    def user(self, s: Sender) -> Optional[dict]:
        """The whitelisted lead RTO, or None. Ids in LEAD_RTO_TELEGRAM_IDS are added on first use."""
        u = self.store.get_lead_rto(s.user_id)
        if u is None and s.user_id in self.lead_ids:
            u = self.store.add_lead_rto(s.user_id, s.name, added_by="LEAD_RTO_TELEGRAM_IDS")
        elif u is None and settings.BOT_OPEN_ACCESS:      # demo: anyone with the link is let in
            u = self.store.add_lead_rto(s.user_id, s.name, added_by="BOT_OPEN_ACCESS")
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
        sites = [x for x in every if not self._finished(x)] if cmd in ("status", "check") else every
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
        only = [x for x in every if not self._finished(x)] if cmd in ("status", "check") else every
        return self.resolve_site(s, u, [only[0]["id"]])

    def _on_timeline(self, site_id: str) -> Callable[[dict], bool]:
        """Keeps a flag when its week is one of the dashboard's weekly checks (matched by date), so the bot
        and the dashboard's Insights show the same flags. Flags without a week (on-site reports) are kept.
        Civil's weekly_progress has weeks the dashboard timeline does not (10-56); their flags are hidden."""
        dates = self.timeline(site_id)
        if dates is None:
            return lambda f: True
        week_dates = {p["week"]: str(p["date"]) for p in self.store.list_progress(site_id)}
        return lambda f: f.get("week") is None or week_dates.get(f["week"]) in dates

    def _flags(self, site_id: str, week: Optional[int] = None, include_resolved: bool = False) -> List[dict]:
        """Flags the bot shows (payment checks are left to the dashboard). Each site (Zone 1-4) is one
        area: the zones table only holds unsurveyed placeholder splits, so the bot does not use it."""
        keep = self._on_timeline(site_id)
        rows = self.store.list_flags(site_id, include_resolved=include_resolved) if include_resolved \
            else self.store.list_flags(site_id, week=week)
        return [f for f in rows if f["type"] not in HIDDEN_FLAG_TYPES and keep(f)]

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
        week_row = []
        if overview["latest"]:
            latest, first = overview["latest"]["week"], self._weeks(sid)[0]
            week_row = [(f"📅 Week {latest}", f"week {sid} {latest}")] \
                + ([(f"🔍 Week {first} → {latest}", f"compare {sid} {first} {latest}")] if first != latest else [])
        line, check_row = self._check_shortcut(sid)
        buttons = self._rows(check_row, week_row, self._home_row(u, sid, overview=False))
        return Result(fmt.status(overview, flags) + line, site_id=sid, buttons=buttons)

    def week(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site, rest = self.resolve_site(s, u, args)
        sid, wk = site["id"], self._week_of(site, rest)
        summary = self._summary(sid, wk)
        summary = {**summary, "flags": [f for f in summary["flags"] if f["type"] not in HIDDEN_FLAG_TYPES]}
        date = next((str(p["date"]) for p in self.store.list_progress(sid) if p["week"] == wk), None)
        line, check_row = self._check_shortcut(sid, date)
        buttons = self._rows(check_row, self._prev_next("week", sid, wk), self._home_row(u, sid))
        return Result(fmt.week_summary(summary) + line, site_id=sid, buttons=buttons)

    def _check_shortcut(self, site_id: str, date: Optional[str] = None) -> Tuple[str, List[Button]]:
        """The site check of the latest week, straight from Site status (or that week's screen): a status line
        and [✅ matches] [❌ dispute] buttons. Nothing when date is given and is not the latest week."""
        try:
            w = self.checks.latest(site_id)
        except Exception:
            return "", []
        if date is not None and date != w.date:
            return "", []
        c = self.checks.current(site_id, w.week)
        return fmt.check_line(w, c), [(f"✅ Week {w.week} is right", f"checkok {site_id}"),
                                      (f"❌ Correct Week {w.week} 📷", f"checkno {site_id}")]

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
        """/flags [site] [week number | done]."""
        u = self._require(s)
        found = self._site_for(s, u, "flags", args)
        if isinstance(found, Result):
            return found
        site, rest = found
        sid = site["id"]
        if rest and rest[0].lower() in ("done", "resolved"):
            done = [f for f in self._flags(sid, include_resolved=True) if f["resolved"]]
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
        if flag["site_id"] not in self.site_ids_for(u) or is_demo_flag(flag):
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
        text = fmt.flag_card(site["name"], flag, None, self.flag_service.creator_name(flag),
                             self.flag_service.events(flag), self.flag_service.photo_count(flag))
        allowed = actions_for(flag["status"])
        acts = [(label, f"{a} {fid}") for a, label in ACTION_LABEL.items() if a in allowed]
        back = [("‹ Flags", f"flags {sid}")]
        buttons = self._rows(acts, back + self._home_row(u, sid, overview=False))
        return Result(header + text, site_id=sid, buttons=buttons)

    def _check(self, flag: dict, action: str) -> None:
        if action not in actions_for(flag["status"]):
            raise BotError(f"#{flag['id']} is {flag['status']}, so it cannot be {fmt.DONE[action].split(' ', 1)[1].lower()} now.")

    def _act(self, s: Sender, u: dict, flag: dict, action: str, **kw) -> Result:
        try:
            out = self.flag_service.act(flag, action, u["name"] or s.name, "telegram", telegram_user_id=s.user_id,
                                        today=self.today(), now=demo_now(), **kw)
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

    def dispute(self, s: Sender, args: List[str]) -> Result:
        """The AI reading is wrong: a short typed reason."""
        u, flag = self._start(s, args)
        self._check(flag, "dispute")
        reason = " ".join(args[1:]).strip()
        if reason:                                      # /dispute 12 truck hid the cleared area
            return self._act(s, u, flag, "dispute", reason=reason)
        return self._ask(s, "dispute_reason", flag, fmt.ask_dispute_reason(flag))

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
        """First tap asks to confirm; 'yes' resolves it, 'note' asks for a short note first (shown on the dashboard)."""
        u, flag = self._start(s, args)
        self._check(flag, "resolve")
        if args[1:2] == ["yes"]:
            return self._act(s, u, flag, "resolve")
        if args[1:2] == ["note"]:
            self.awaiting[s.user_id] = Pending("resolve_note", flag["id"], flag["site_id"], {}, time.time() + AWAIT_SECONDS)
            return Result(fmt.ask_resolve_note(flag), site_id=flag["site_id"], buttons=[[("Cancel", f"view {flag['id']}")]])
        return Result(fmt.ask_resolve(flag), site_id=flag["site_id"],
                      buttons=[[("✅ Yes, resolved", f"resolve {flag['id']} yes")],
                               [("📝 Resolved, add a note", f"resolve {flag['id']} note")],
                               [("Cancel", f"view {flag['id']}")]])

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
                return self._act(s, u, flag, "dispute", reason=text)
            if p.kind == "resolve_note":
                if not text:
                    raise BotError("Type a short note, or go back and tap ✅ Yes, resolved.")
                return self._act(s, u, flag, "resolve", reason=text[:500])
            if p.kind == "defer_date":
                return self._ask_defer_reason(s, flag, self._parse_date(text))
            if p.kind == "defer_reason":
                return self._act(s, u, flag, "defer", reason=text, deferred_until=p.data["until"])
            if p.kind == "claim_reason":
                site, _ = self.resolve_site(s, u, [p.site_id])
                return self._review(s, u, site, p.data["month"], "questioned", text)
            if p.kind == "check_value":
                return self._check_got_value(s, u, p, text)
            if p.kind == "check_reason":
                if not text:
                    raise BotError("Type a short reason.")
                p.data["reason"] = text[:300]
                return self._check_ask(s, "check_photo", p.site_id, p.data, fmt.ask_check_photo())
            if p.kind == "check_photo":
                raise BotError("Send a photo (not text) of what you see.")
            if p.kind == "report_note":
                if not text:
                    raise BotError("Type what you found.")
                site, _ = self.resolve_site(s, u, [p.site_id])
                p.data["comment"] = text[:1000]
                self.awaiting[s.user_id] = Pending("report_photo", None, site["id"], p.data, time.time() + AWAIT_SECONDS)
                return Result(fmt.ask_report_photo(site["name"], p.data["week"]), site_id=site["id"],
                              buttons=[[("💾 Save without photo", f"reportsave {site['id']}")], [("Cancel", "cancel")]])
            if p.kind == "report_photo":
                raise BotError("Send a photo, or tap 💾 Save without photo.")
            if p.kind == "issue_comment":
                if not text:
                    raise BotError("Type a short comment.")
                site, _ = self.resolve_site(s, u, [p.site_id])
                return self._issue_save(s, u, site, p.data, text)
            raise BotError("Tap one of the buttons above first.")
        except BotError as exc:
            if not isinstance(exc, NotAuthorised):          # let them try again
                p.deadline = time.time() + AWAIT_SECONDS
                self.awaiting[s.user_id] = p
            return Result(f"⚠️ {exc}")

    def take_photo(self, s: Sender, data: bytes = b"", caption: Optional[str] = None,
                   file_id: Optional[str] = None, mime: str = "image/jpeg",
                   sent_at: Optional[datetime.datetime] = None) -> Result:
        """A photo is the evidence of a site check dispute when the bot asked for one; otherwise it raises an
        issue from site: the bot asks which zone (and for a comment if there was no caption), then saves it."""
        try:
            u = self._require(s)
        except NotAuthorised as exc:
            return Result(str(exc))
        p = self.awaiting.get(s.user_id)
        if not data:
            return Result(fmt.no_photos(), buttons=[[("🏠 Menu", "menu")]])
        if p is not None and p.kind == "report_photo" and p.deadline >= time.time():
            site, _ = self.resolve_site(s, u, [p.site_id])
            try:
                return self._report_save(s, u, site, p.data, data, mime, file_id)
            except BotError as exc:
                return Result(f"⚠️ {exc}")
        if p is None or p.deadline < time.time() or p.kind != "check_photo":
            return self._issue_start(s, u, data, caption, file_id, mime, sent_at)
        site = self.store.get_site(p.site_id)
        data_ = {**p.data, "photo": bytes(data), "mime": mime}
        w = self.checks.latest(p.site_id)
        return self._check_ask(s, "check_confirm", p.site_id, data_,
                               fmt.check_confirm(metric_label(p.site_id), w, data_["value"], data_["reason"]),
                               rows=[[("✅ Submit", f"checksave {p.site_id}")]])

    # ---- issues raised from site: photo + comment, for one zone and the week it was sent in ----

    def _issue_start(self, s: Sender, u: dict, data: bytes, caption: Optional[str], file_id: Optional[str],
                     mime: str, sent_at: Optional[datetime.datetime]) -> Result:
        sent_at = sent_at or datetime.datetime.now(datetime.timezone.utc)
        if demo_today() is not None:               # demo: dated to DEMO_TODAY, at the time it was sent
            local = sent_at.astimezone(SITE_TZ)
            sent_at = datetime.datetime.combine(demo_today(), local.time(), SITE_TZ)
        info = {"photo": bytes(data), "mime": mime, "comment": (caption or "").strip()[:1000],
                "file_id": file_id, "sent_at": sent_at.isoformat()}
        self.awaiting[s.user_id] = Pending("issue_zone", None, None, info, time.time() + AWAIT_SECONDS)
        zones = sorted(self.summaries.sites(self.site_ids_for(u)), key=lambda x: x["name"])
        return Result(fmt.ask_issue_zone(bool(info["comment"])),
                      buttons=[[(f"🏗 {x['name']}", f"issuezone {x['id']}")] for x in zones] + [[("Cancel", "cancel")]])

    def issue_zone(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        p = self.awaiting.get(s.user_id)
        if p is None or p.kind != "issue_zone" or p.deadline < time.time():
            raise BotError("That button has expired. Send the photo again.")
        site, _ = self.resolve_site(s, u, args[:1])
        if not p.data["comment"]:
            self.awaiting[s.user_id] = Pending("issue_comment", None, site["id"], p.data, time.time() + AWAIT_SECONDS)
            return Result(fmt.ask_issue_comment(site["name"]), site_id=site["id"], buttons=[[("Cancel", "cancel")]])
        return self._issue_save(s, u, site, p.data, p.data["comment"])

    # ---- report a discrepancy: zone, week, note, optional photo (no % needed; for the audit trail) ----

    def _report_weeks(self, site_id: str) -> List[int]:
        """The latest four weeks on the dashboard timeline, newest first (else the four up to this week)."""
        dates = sorted(self.timeline(site_id) or [])
        weeks = sorted({self.issues.week_for(site_id, datetime.date.fromisoformat(str(d)[:10]))[0] for d in dates})
        if not weeks:
            now = self.issues.week_for(site_id, self.today())[0]
            weeks = list(range(max(1, now - 3), now + 1))
        return weeks[::-1][:4]

    def report(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        if not args:
            pick = self._picker(s, u, "report")
            if pick is not None:
                return pick
        site, rest = self._site_for(s, u, "report", args) if args else self._site_for(s, u, "report", [])
        if not rest:
            weeks = self._report_weeks(site["id"])
            label = lambda w: f"Week {w} · {self.issues.week_date(site['id'], w).strftime('%d %b').lstrip('0')}"
            return Result(fmt.ask_report_week(site["name"]), site_id=site["id"],
                          buttons=[[(label(w), f"report {site['id']} {w}")] for w in weeks] + [[("🏠 Menu", "menu")]])
        week = _int(rest[0], "Week")
        self.awaiting[s.user_id] = Pending("report_note", None, site["id"], {"week": week}, time.time() + AWAIT_SECONDS)
        return Result(fmt.ask_report_note(site["name"], week), site_id=site["id"], buttons=[[("Cancel", "cancel")]])

    def report_save(self, s: Sender, args: List[str]) -> Result:
        """Save the report without a photo."""
        u = self._require(s)
        p = self.awaiting.get(s.user_id)
        if p is None or p.kind != "report_photo" or p.deadline < time.time():
            raise BotError("That button has expired. Open 📝 Report a discrepancy again.")
        site, _ = self.resolve_site(s, u, [p.site_id])
        return self._report_save(s, u, site, p.data, None, "image/jpeg", None)

    def _report_save(self, s: Sender, u: dict, site: dict, data: dict, photo: Optional[bytes], mime: str,
                     file_id: Optional[str]) -> Result:
        try:
            now = datetime.datetime.now(SITE_TZ)
            if demo_today() is not None:               # demo: dated to DEMO_TODAY, at the time it was sent
                now = datetime.datetime.combine(demo_today(), now.time(), SITE_TZ)
            row = self.issues.raise_issue(site["id"], data["comment"], photo, mime, u.get("name") or s.name,
                                          now, telegram_user_id=s.user_id,
                                          telegram_file_id=file_id, week=data["week"], photo_required=False)
        except IssueError as exc:
            raise BotError(str(exc))
        self.awaiting.pop(s.user_id, None)
        return Result(fmt.issue_saved(site["name"], row["week"], data["comment"]), site_id=site["id"],
                      buttons=[[("🏠 Menu", "menu")]])

    def _issue_save(self, s: Sender, u: dict, site: dict, data: dict, comment: str) -> Result:
        try:
            row = self.issues.raise_issue(site["id"], comment, data["photo"], data["mime"], u.get("name") or s.name,
                                          datetime.datetime.fromisoformat(data["sent_at"]), telegram_user_id=s.user_id,
                                          telegram_file_id=data.get("file_id"))
        except IssueError as exc:
            raise BotError(str(exc))
        self.awaiting.pop(s.user_id, None)
        return Result(fmt.issue_saved(site["name"], row["week"], comment), site_id=site["id"],
                      buttons=[[("🏠 Menu", "menu")]])

    # ---- site check: the Lead RTO checks this week's AI reading on site -------------------------

    def _check_ask(self, s: Sender, kind: str, site_id: str, data: dict, text: str, rows=()) -> Result:
        self.awaiting[s.user_id] = Pending(kind, None, site_id, data, time.time() + AWAIT_SECONDS)
        return Result(text, site_id=site_id, buttons=self._rows(*rows, [("Cancel", f"check {site_id}")]))

    def _latest(self, site_id: str):
        try:
            return self.checks.latest(site_id)
        except SiteCheckError as exc:
            raise BotError(str(exc))
        except Exception as exc:
            raise BotError(f"This week's AI reading could not be loaded ({fmt.e(type(exc).__name__)}).")

    def check(self, s: Sender, args: List[str], header: str = "") -> Result:
        """/check [site]: this week's AI reading, and whether it matches the site."""
        u = self._require(s)
        found = self._site_for(s, u, "check", args)
        if isinstance(found, Result):
            return found
        site, _ = found
        sid, w = site["id"], self._latest(site["id"])
        current = self.checks.current(sid, w.week)
        buttons = self._rows([("✅ Yes, it matches", f"checkok {sid}"), ("❌ No, correct it", f"checkno {sid}")],
                             self._home_row(u, sid, overview=False))
        return Result(header + fmt.check_card(site["name"], metric_label(sid), w, current), site_id=sid, buttons=buttons)

    def _check_site(self, s: Sender, u: dict, args: List[str]) -> dict:
        if not args:
            raise BotError("That button has expired. Open 📋 Site check again.")
        site, _ = self.resolve_site(s, u, [args[0]])
        return site

    def _told(self, s: Sender, site: dict, c: dict) -> List[Outgoing]:
        others = [x for x in self.store.list_lead_rtos(site["id"]) if x["telegram_user_id"] != s.user_id]
        return [Outgoing(x["telegram_user_id"], fmt.check_notice(site["name"], metric_label(site["id"]), c), site["id"],
                         buttons=[[("📋 Open site check", f"check {site['id']}")]]) for x in others]

    def check_ok(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site = self._check_site(s, u, args)
        c = self.checks.verify(site["id"], u["name"] or s.name, telegram_user_id=s.user_id, created_at=demo_now())
        r = Result(fmt.check_saved(site["name"], metric_label(site["id"]), c), site_id=site["id"],
                   buttons=[[("📊 Site status", f"status {site['id']}"), ("🏠 Menu", "menu")]])
        r.notify = self._told(s, site, c)
        return r

    def check_no(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site = self._check_site(s, u, args)
        w = self._latest(site["id"])
        picks = sorted({int(x) for x in (w.ai_value - 1, w.ai_value - 2, w.prev_value, w.ai_value - 6)
                        if x is not None and 0 <= x < w.ai_value}, reverse=True)[:4]
        rows = [[(f"{p}%", f"checkval {site['id']} {p}") for p in picks]] if picks else []
        rows.append([("📝 Report without a %", f"report {site['id']} {w.week}")])
        return self._check_ask(s, "check_value", site["id"], {"week": w.week},
                               fmt.ask_check_value(metric_label(site["id"]), w), rows=rows)

    def check_value(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site = self._check_site(s, u, args)
        p = self.awaiting.get(s.user_id)
        if p is None or p.kind != "check_value" or p.site_id != site["id"] or p.deadline < time.time():
            raise BotError("That button has expired. Open 📋 Site check again.")
        return self._check_got_value(s, u, p, " ".join(args[1:]))

    def _check_got_value(self, s: Sender, u: dict, p: Pending, text: str) -> Result:
        m = re.fullmatch(r"(\d{1,3}(?:\.\d)?)\s*%?", text.strip())
        if not m or not 0 <= float(m.group(1)) <= 100:
            self.awaiting[s.user_id] = p
            raise BotError("Type a number between 0 and 100, e.g. 90.")
        value = float(m.group(1))
        return self._check_ask(s, "check_reason", p.site_id, {**p.data, "value": value},
                               fmt.ask_check_reason(metric_label(p.site_id), value))

    def check_save(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site = self._check_site(s, u, args)
        p = self.awaiting.get(s.user_id)
        if p is None or p.kind != "check_confirm" or p.site_id != site["id"] or p.deadline < time.time():
            raise BotError("That button has expired. Open 📋 Site check again.")
        sid, w = site["id"], self._latest(site["id"])
        if w.week != p.data["week"]:
            self.awaiting.pop(s.user_id, None)
            raise BotError(f"A newer week (Week {w.week}) has come in. Check that week instead.")
        before = self._claim_total(sid)
        try:
            c = self.checks.dispute(sid, p.data["value"], p.data["reason"], p.data["photo"], u["name"] or s.name,
                                    telegram_user_id=s.user_id, mime=p.data.get("mime", "image/jpeg"),
                                    created_at=demo_now())
        except SiteCheckError as exc:
            raise BotError(str(exc))
        self.awaiting.pop(s.user_id, None)
        after = self._claim_total(sid)
        questioned = self._auto_question(s, u, site, c, w)
        r = Result(fmt.check_saved(site["name"], metric_label(sid), c, before and before[1], after and after[1],
                                   after and after[0], questioned=questioned), site_id=sid,
                   buttons=[[("💰 See the claim", f"finance {sid}"), ("🏠 Menu", "menu")]])
        r.notify = self._told(s, site, c)
        return r

    def _auto_question(self, s: Sender, u: dict, site: dict, c: dict, w) -> Optional[str]:
        """A correction puts that week's monthly claim up for questioning, with the figures as the reason, so the
        QS checks it before certifying. Returns the month, or None if the review could not be recorded (the
        correction itself is saved either way)."""
        month = str(w.date)[:7]
        reason = (f"Week {c['week']} corrected on site: {fmt.num(float(c['rto_value']))}% "
                  f"(camera said {fmt.num(float(c['ai_value']))}%). {c.get('reason') or ''}").strip()
        try:
            self.claims.review(site["id"], month, "questioned", u["name"] or s.name, "telegram",
                               reason=reason[:500], telegram_user_id=s.user_id, basis="site", created_at=demo_now())
            return month
        except Exception:
            return None

    def _claim_total(self, site_id: str) -> Optional[Tuple[str, float]]:
        """(month, total) of the latest monthly claim, or None when there is none."""
        try:
            c = self.claims.claim(site_id)
            return c.month, c.total
        except Exception:
            return None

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
                                   telegram_user_id=s.user_id, created_at=demo_now())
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

    # ---- free text --------------------------------------------------------------------------

    def site_for_question(self, s: Sender, text: str) -> Tuple[dict, dict]:
        u = self._require(s)
        words = re.findall(r"[a-z0-9_]+", text.lower())
        site, _ = self.resolve_site(s, u, words)
        return u, site

    def handle(self, s: Sender, command: str, args: List[str]) -> Result:
        table = {
            "start": lambda: self.start(s), "menu": lambda: self.menu(s),
            "help": lambda: Result(fmt.HELP, buttons=[[("🏠 Menu", "menu")]]),
            "sites": lambda: self.sites(s), "status": lambda: self.status(s, args),
            "week": lambda: self.week(s, args), "compare": lambda: self.compare(s, args),
            "flags": lambda: self.flags(s, args), "view": lambda: self.view(s, args),
            "resolve": lambda: self.resolve(s, args),
            "defer": lambda: self.defer(s, args), "deferdate": lambda: self.defer_date(s, args),
            "dispute": lambda: self.dispute(s, args),
            "check": lambda: self.check(s, args), "checkok": lambda: self.check_ok(s, args),
            "checkno": lambda: self.check_no(s, args), "checkval": lambda: self.check_value(s, args),
            "checksave": lambda: self.check_save(s, args), "issuezone": lambda: self.issue_zone(s, args),
            "report": lambda: self.report(s, args), "reportsave": lambda: self.report_save(s, args),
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
