"""
What every bot command does, independent of Telegram: a command, its arguments and who sent it go
in; the reply (and any message to another user, e.g. an approval) comes out.
backend/telegram_bot/app.py adapts this to python-telegram-bot and logs every query to audit_log.

The bot is a private-chat query tool for RTOs: it answers questions about site progress,
confidence, payments and flags from the stored measurements. It does not post to groups.

Roles: lead_rto (every site; approves users), rto (assigned sites; can also file on-site reports).
Users who have not been approved can only use /start and /help.
"""
import datetime
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from backend.config import settings
from backend.services.site_store import SiteStore
from backend.services.summary_service import NotFound, SummaryService
from backend.telegram_bot import formatting as fmt

ROLES = ("lead_rto", "rto")


class BotError(Exception):
    """A user-facing refusal or mistake; its text is sent back as the reply."""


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


@dataclass
class Outgoing:
    chat_id: int
    text: str
    site_id: Optional[str] = None


Button = Tuple[str, str]          # (label, callback data: "<command> <args...>", at most 64 bytes)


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
        self.last_site: Dict[int, str] = {}   # user -> site last asked about (in memory; resets on restart)

    # ---- who is asking ----------------------------------------------------------------------

    def user(self, s: Sender) -> Optional[dict]:
        return self.store.get_tg_user(s.user_id)

    def _require(self, s: Sender, roles: Sequence[str] = ROLES) -> dict:
        u = self.user(s)
        if u is None:
            raise BotError("You are not registered yet. Send /start first.")
        if not u["approved"]:
            raise BotError("Your access is waiting for the lead RTO's approval.")
        if u["role"] not in roles:
            if u["role"] not in ROLES:
                raise BotError(f"Your role ({u['role']}) no longer has access. Ask the lead RTO to re-approve you.")
            raise BotError(f"Only the lead RTO can do that (you are: {u['role']}).")
        return u

    def site_ids_for(self, u: dict) -> List[str]:
        if u["role"] == "lead_rto":
            return [x["id"] for x in self.store.list_sites()]
        return self.store.tg_user_sites(u["telegram_user_id"])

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
        u = self.store.create_tg_user(s.user_id, s.name, s.username)
        if s.user_id in self.lead_ids and not (u["approved"] and u["role"] == "lead_rto"):
            self.store.approve_tg_user(s.user_id, "lead_rto", [], approved_by=None)
            r = self.sites(s)
            r.reply = f"👋 Welcome {fmt.e(s.name)}, you're the <b>lead RTO</b>.\n\n" + r.reply
            return r
        if u["approved"] and u["role"] in ROLES:
            r = self.sites(s)
            r.reply = f"👋 Welcome back {fmt.e(s.name)}.\n\n" + r.reply
            return r
        notes = [Outgoing(lead, f"🆕 <b>{fmt.e(s.name)}</b>" + (f" (@{fmt.e(s.username)})" if s.username else "")
                          + f" asked for access.\nApprove with:\n<code>/approve {s.user_id} rto &lt;site&gt;</code>\n"
                            f"(or lead_rto; site can be a list like spidle,civil or all)")
                 for lead in self._lead_chats() if lead != s.user_id]
        return Result(f"Hi {fmt.e(s.name)}. Your request is with the lead RTO. "
                      f"You will get a message here once you are approved.\nYour Telegram id: <code>{s.user_id}</code>",
                      notify=notes)

    def _lead_chats(self) -> List[int]:
        ids = set(self.lead_ids)
        for site in self.store.list_sites():
            ids |= {u["telegram_user_id"] for u in self.store.list_site_users(site["id"], ("lead_rto",))}
        return sorted(ids)

    def approve(self, s: Sender, args: List[str]) -> Result:
        self._require(s, ("lead_rto",))
        if len(args) != 3:
            raise BotError("Usage: /approve &lt;user_id&gt; &lt;rto|lead_rto&gt; &lt;site,site|all&gt;")
        uid = int(args[0]) if args[0].isdigit() else None
        role = args[1].lower()
        target = self.store.get_tg_user(uid) if uid else None
        if target is None:
            raise BotError("No such user. They must send /start to the bot first; /pending lists who has.")
        if role not in ROLES:
            raise BotError(f"Role must be one of: {', '.join(ROLES)}.")
        known = [x["id"] for x in self.store.list_sites()]
        site_ids = known if args[2].lower() == "all" else [x.strip().lower() for x in args[2].split(",") if x.strip()]
        unknown = [x for x in site_ids if x not in known]
        if unknown or not site_ids:
            raise BotError(f"Unknown site(s): {', '.join(unknown) or '(none given)'}. Known: {', '.join(known)}.")
        self.store.approve_tg_user(uid, role, site_ids, approved_by=s.user_id)
        where = "every site" if role == "lead_rto" else ", ".join(site_ids)
        return Result(f"✅ {fmt.e(target['name'])} approved as <b>{role}</b> for {where}.",
                      notify=[Outgoing(uid, f"✅ You are approved as <b>{role}</b> for {where}. "
                                            "Ask me anything about your sites, or /help.")])

    def pending(self, s: Sender) -> Result:
        self._require(s, ("lead_rto",))
        rows = self.store.list_pending_users()
        if not rows:
            return Result("Nobody is waiting for approval.")
        return Result("<b>Waiting for approval</b>\n" + "\n".join(
            f"• {fmt.e(u['name'])}" + (f" (@{fmt.e(u['username'])})" if u.get("username") else "")
            + f": <code>/approve {u['telegram_user_id']} rto &lt;site&gt;</code>" for u in rows))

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
        flags = self.store.list_flags(sid)
        buttons = []
        if overview["latest"]:
            latest, first = overview["latest"]["week"], self._weeks(sid)[0]
            buttons = self._rows(
                [(f"📅 Week {latest}", f"week {sid} {latest}"), ("💵 Payment", f"payment {sid} {latest}")],
                [(f"🚩 Flags ({len(flags)})", f"flags {sid}")]
                + ([(f"🔍 Week {first} → {latest}", f"compare {sid} {first} {latest}")] if first != latest else []),
                self._home_row(u, sid, overview=False))
        return Result(fmt.status(overview, flags), site_id=sid, buttons=buttons)

    def week(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site, rest = self.resolve_site(s, u, args)
        sid, wk = site["id"], self._week_of(site, rest)
        summary = self._summary(sid, wk)
        buttons = self._rows(self._prev_next("week", sid, wk),
                             [("💵 Payment", f"payment {sid} {wk}"), ("🚩 Flags", f"flags {sid} {wk}")],
                             self._home_row(u, sid))
        return Result(fmt.week_summary(summary, bool(site.get("area_is_placeholder"))), site_id=sid, buttons=buttons)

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
        pays = [p for p in self.store.list_payments(site["id"]) if a < p["week"] <= b]
        amounts = [float(p["amount"]) for p in pays if p.get("amount") is not None]
        between = round(sum(amounts), 2) if amounts and len(amounts) == len(pays) else None
        flags = [f for f in self.store.list_flags(site["id"]) if f.get("week") and a < f["week"] <= b]
        sid = site["id"]
        quick = [(label, f"compare {sid} {x} {y}") for label, x, y in
                 (("Last week", weeks[-2], latest), ("Whole project", first, latest)) if (x, y) != (a, b)]
        buttons = self._rows([(f"📅 Week {a}", f"week {sid} {a}"), (f"📅 Week {b}", f"week {sid} {b}")],
                             quick, self._home_row(u, sid))
        return Result(fmt.compare(site["name"], sa, sb, between, site["currency"], flags), site_id=sid, buttons=buttons)

    def payment(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site, rest = self.resolve_site(s, u, args)
        sid, wk = site["id"], self._week_of(site, rest)
        summary = self._summary(sid, wk)
        totals = self.summaries.payments(sid)["totals"]
        buttons = self._rows(self._prev_next("payment", sid, wk), [(f"📅 Week {wk} details", f"week {sid} {wk}")],
                             self._home_row(u, sid))
        return Result(fmt.payment(summary, totals), site_id=sid, buttons=buttons)

    def flags(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site, rest = self.resolve_site(s, u, args)
        week = _int(rest[0], "Week") if rest else None
        rows = self.store.list_flags(site["id"], week=week)
        buttons = self._rows(([("All weeks", f"flags {site['id']}")] if week is not None else [])
                             + self._home_row(u, site["id"]))
        return Result(fmt.flags_list(site["name"], rows, week), site_id=site["id"], buttons=buttons)

    # ---- on-site reports (stored for the dashboard; not broadcast) --------------------------

    def flag(self, s: Sender, args: List[str], photo: Optional[bytes] = None) -> Result:
        u = self._require(s)
        site, rest = self.resolve_site(s, u, args)
        if len(rest) < 2:
            raise BotError("Usage: /flag &lt;zone&gt; &lt;message&gt; (send a photo with this as its caption to attach it)")
        zones = {z["id"]: z for z in self.store.list_zones(site["id"])}
        num = re.sub(r"(?i)^(zone|z)", "", rest[0])
        zone_id = rest[0].lower() if rest[0].lower() in zones else f"{site['id']}-z{num}"
        if zone_id not in zones:
            raise BotError(f"Unknown zone '{fmt.e(rest[0])}'. Zones: " + ", ".join(z.split("-z")[-1] for z in zones))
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
        return Result(f"📍 <b>Report #{flag['id']} saved</b>" + (" 📷" if photo_url else "") + "\n"
                      f"{fmt.e(site['name'])} · {fmt.e(zones[zone_id]['name'])}\n<i>{fmt.e(message)}</i>\n\n"
                      "Shows on the dashboard now.", site_id=site["id"],
                      buttons=[[("🚩 Flags", f"flags {site['id']}")]])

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
            "payment": lambda: self.payment(s, args), "flags": lambda: self.flags(s, args),
            "flag": lambda: self.flag(s, args, photo),
            "approve": lambda: self.approve(s, args), "pending": lambda: self.pending(s),
        }
        fn = table.get(command)
        if fn is None:
            return Result(f"Unknown command /{fmt.e(command)}. /help lists the commands.")
        try:
            return fn()
        except BotError as exc:
            return Result(f"⚠️ {exc}")
