"""
What every bot command does, independent of Telegram: a command, its arguments and who sent it go
in; the reply and any notifications to other chats come out. backend/telegram_bot/app.py adapts
this to python-telegram-bot and writes every message in and out to the audit log.

Roles: lead_rto (all sites; approves users, issues payments, links groups), rto (assigned sites;
on-site reports), contractor (assigned sites; acknowledges or disputes issued payments).
Users who have not been approved can only use /start and /help.
"""
import datetime
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from backend.config import settings
from backend.services.site_store import SiteStore
from backend.services.summary_service import NotFound, SummaryService
from backend.telegram_bot import formatting as fmt

ROLES = ("lead_rto", "rto", "contractor")
RTO_ROLES = ("lead_rto", "rto")


class BotError(Exception):
    """A user-facing refusal or mistake; its text is sent back as the reply."""


@dataclass
class Sender:
    user_id: int
    name: str
    username: Optional[str]
    chat_id: int
    chat_type: str          # private | group | supergroup

    @property
    def in_group(self) -> bool:
        return self.chat_type in ("group", "supergroup")


@dataclass
class Outgoing:
    chat_id: int
    text: str
    site_id: Optional[str] = None


@dataclass
class Result:
    reply: Optional[str]
    site_id: Optional[str] = None
    notify: List[Outgoing] = field(default_factory=list)


def lead_ids_from_env() -> List[int]:
    return [int(x) for x in re.findall(r"\d+", settings.LEAD_RTO_TELEGRAM_IDS or "")]


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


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

    # ---- who is asking ----------------------------------------------------------------------

    def user(self, s: Sender) -> Optional[dict]:
        return self.store.get_tg_user(s.user_id)

    def _require(self, s: Sender, roles: Sequence[str] = ROLES) -> dict:
        u = self.user(s)
        if u is None:
            raise BotError("You are not registered. Send /start to the bot in a private chat first.")
        if not u["approved"]:
            raise BotError("Your access is waiting for the lead RTO's approval.")
        if u["role"] not in roles:
            nice = {"lead_rto": "the lead RTO", "rto": "RTOs", "contractor": "contractors"}
            raise BotError(f"Only {' or '.join(nice[r] for r in roles)} can do that (you are: {u['role']}).")
        return u

    def site_ids_for(self, u: dict) -> List[str]:
        if u["role"] == "lead_rto":
            return [x["id"] for x in self.store.list_sites()]
        return self.store.tg_user_sites(u["telegram_user_id"])

    def resolve_site(self, s: Sender, u: dict, tokens: List[str]) -> Tuple[dict, List[str]]:
        """Site named in the arguments, else this group's site, else the user's only site."""
        sites = {x["id"]: x for x in self.store.list_sites()}
        allowed = self.site_ids_for(u)
        rest, named = [], None
        for t in tokens:
            if named is None and t.lower() in sites:
                named = t.lower()
            else:
                rest.append(t)
        if named is None and s.in_group:
            linked = self.store.site_by_chat(s.chat_id)
            named = linked["id"] if linked else None
        if named is None and len(allowed) == 1:
            named = allowed[0]
        if named is None:
            raise BotError("Which site? Add one of: " + ", ".join(allowed) if allowed else "You have no sites yet.")
        if named not in allowed:
            raise BotError(f"You do not have access to '{named}'.")
        return sites[named], rest

    def _week_of(self, site: dict, tokens: List[str], what: str = "Week") -> int:
        if tokens:
            return _int(tokens[0], what)
        progress = self.store.list_progress(site["id"])
        if not progress:
            raise BotError(f"{site['name']} has no measured weeks yet.")
        return progress[-1]["week"]

    def _rto_chats(self, site_id: str, exclude: int) -> List[int]:
        return [u["telegram_user_id"] for u in self.store.list_site_users(site_id, RTO_ROLES)
                if u["telegram_user_id"] != exclude]

    def _summary(self, site_id: str, week: int) -> dict:
        try:
            return self.summaries.week(site_id, week)
        except NotFound as exc:
            raise BotError(str(exc))

    # ---- onboarding -------------------------------------------------------------------------

    def start(self, s: Sender) -> Result:
        if s.in_group:
            return Result("Send /start to me in a private chat to register.")
        u = self.store.create_tg_user(s.user_id, s.name, s.username)
        if s.user_id in self.lead_ids and not (u["approved"] and u["role"] == "lead_rto"):
            u = self.store.approve_tg_user(s.user_id, "lead_rto", [], approved_by=None)
            return Result(f"Welcome {fmt.e(s.name)}. You are set up as <b>lead RTO</b> with access to every site.\n\n" + fmt.HELP)
        if u["approved"]:
            return Result(f"Welcome back {fmt.e(s.name)} ({u['role']}). /help lists the commands.")
        notes = [Outgoing(lead, f"🆕 <b>{fmt.e(s.name)}</b>" + (f" (@{fmt.e(s.username)})" if s.username else "")
                          + f" asked for access.\nApprove with:\n<code>/approve {s.user_id} contractor &lt;site&gt;</code>\n"
                            f"(or rto / lead_rto; site can be a list like spidle,civil or all)")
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
            raise BotError("Usage: /approve &lt;user_id&gt; &lt;lead_rto|rto|contractor&gt; &lt;site,site|all&gt;")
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
                      notify=[Outgoing(uid, f"✅ You are approved as <b>{role}</b> for {where}. /help lists what you can do.")])

    def pending(self, s: Sender) -> Result:
        self._require(s, ("lead_rto",))
        rows = self.store.list_pending_users()
        if not rows:
            return Result("Nobody is waiting for approval.")
        return Result("<b>Waiting for approval</b>\n" + "\n".join(
            f"• {fmt.e(u['name'])}" + (f" (@{fmt.e(u['username'])})" if u.get("username") else "")
            + f": <code>/approve {u['telegram_user_id']} contractor &lt;site&gt;</code>" for u in rows))

    def linkgroup(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s, ("lead_rto",))
        if not s.in_group:
            raise BotError("Run /linkgroup inside the site's group chat.")
        known = {x["id"]: x for x in self.store.list_sites()}
        if len(args) != 1 or args[0].lower() not in known:
            raise BotError("Usage: /linkgroup &lt;site&gt;. Sites: " + ", ".join(known))
        site = known[args[0].lower()]
        self.store.link_site_chat(site["id"], s.chat_id)
        return Result(f"🔗 This group is now the shared record for <b>{fmt.e(site['name'])}</b>. "
                      "Weekly summaries are posted here and every message is logged.", site_id=site["id"])

    # ---- read-only views --------------------------------------------------------------------

    def sites(self, s: Sender) -> Result:
        u = self._require(s)
        return Result(fmt.sites_list(self.summaries.sites(self.site_ids_for(u))))

    def status(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site, _ = self.resolve_site(s, u, args)
        [overview] = self.summaries.sites([site["id"]])
        return Result(fmt.status(overview, self.store.list_flags(site["id"])), site_id=site["id"])

    def week(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site, rest = self.resolve_site(s, u, args)
        if not rest:
            raise BotError("Usage: /week &lt;n&gt; [site]")
        summary = self._summary(site["id"], _int(rest[0], "Week"))
        return Result(fmt.week_summary(summary, bool(site.get("area_is_placeholder"))), site_id=site["id"])

    def compare(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site, rest = self.resolve_site(s, u, args)
        if len(rest) < 2:
            raise BotError("Usage: /compare &lt;week a&gt; &lt;week b&gt; [site]")
        a, b = sorted((_int(rest[0], "Week a"), _int(rest[1], "Week b")))
        if a == b:
            raise BotError("Pick two different weeks.")
        sa, sb = self._summary(site["id"], a), self._summary(site["id"], b)
        pays = [p for p in self.store.list_payments(site["id"]) if a < p["week"] <= b]
        amounts = [float(p["amount"]) for p in pays if p.get("amount") is not None]
        between = round(sum(amounts), 2) if amounts and len(amounts) == len(pays) else None
        flags = [f for f in self.store.list_flags(site["id"]) if f.get("week") and a < f["week"] <= b]
        return Result(fmt.compare(site["name"], sa, sb, between, site["currency"], flags), site_id=site["id"])

    def payment(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s)
        site, rest = self.resolve_site(s, u, args)
        summary = self._summary(site["id"], self._week_of(site, rest))
        totals = self.summaries.payments(site["id"])["totals"]
        ack = summary["payment"].get("acknowledged_by")
        ack_user = self.store.get_tg_user(ack) if ack else None
        return Result(fmt.payment(summary, totals, ack_user["name"] if ack_user else None), site_id=site["id"])

    # ---- payment workflow -------------------------------------------------------------------

    def issue(self, s: Sender, args: List[str]) -> Result:
        self._require(s, ("lead_rto",))
        site, rest = self.resolve_site(s, self.user(s), args)
        if not rest:
            raise BotError("Usage: /issue &lt;week&gt; [site]")
        week = _int(rest[0], "Week")
        summary = self._summary(site["id"], week)
        pay = summary["payment"]
        if pay["status"] != "draft":
            raise BotError(f"Week {week} is already {pay['status']}.")
        if pay["amount"] is None:
            raise BotError(f"Week {week} cannot be issued: {pay['formula']}.")
        group = site.get("telegram_chat_id")
        if not group:
            raise BotError(f"{site['name']} has no group yet. In its group chat run /linkgroup {site['id']} first.")
        self.store.update_payment(site["id"], week, {"status": "issued", "issued_at": _now(), "issued_by": s.user_id})
        text = fmt.week_summary(self._summary(site["id"], week), bool(site.get("area_is_placeholder")))
        text += "\n\n📣 <b>Payment issued.</b> Contractor: reply /ack {w} to acknowledge or /dispute {w} &lt;reason&gt;.".format(w=week)
        post = Outgoing(group, text, site["id"])
        if s.chat_id == group:
            return Result(None, site_id=site["id"], notify=[post])
        return Result(f"✅ Week {week} issued ({fmt.money(pay['amount'], pay['currency'])}). Summary posted to the site group.",
                      site_id=site["id"], notify=[post])

    def ack(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s, ("contractor",))
        site, rest = self.resolve_site(s, u, args)
        if not rest:
            raise BotError("Usage: /ack &lt;week&gt; [site]")
        week = _int(rest[0], "Week")
        pay = self._summary(site["id"], week)["payment"]
        if pay["status"] != "issued":
            raise BotError(f"Week {week} is {pay['status']}; only an issued payment can be acknowledged.")
        self.store.update_payment(site["id"], week, {"status": "acknowledged", "acknowledged_by": s.user_id,
                                                     "acknowledged_at": _now()})
        text = (f"✅ <b>{fmt.e(s.name)}</b> acknowledged the week {week} payment for {fmt.e(site['name'])}: "
                f"{fmt.e(pay['formula'])}")
        return self._announce(s, site, text)

    def dispute(self, s: Sender, args: List[str]) -> Result:
        u = self._require(s, ("contractor",))
        site, rest = self.resolve_site(s, u, args)
        if len(rest) < 2:
            raise BotError("Usage: /dispute &lt;week&gt; &lt;reason&gt;")
        week = _int(rest[0], "Week")
        reason = " ".join(rest[1:]).strip()
        pay = self._summary(site["id"], week)["payment"]
        if pay["status"] not in ("issued", "acknowledged"):
            raise BotError(f"Week {week} is {pay['status']}; only an issued or acknowledged payment can be disputed.")
        self.store.update_payment(site["id"], week, {"status": "disputed"})
        flag = self.store.add_flag({
            "site_id": site["id"], "week": week, "type": "dispute", "severity": "critical", "source": "telegram",
            "created_by": s.user_id,
            "message": f"{s.name} disputed the week {week} payment ({pay['formula']}): {reason}"})
        text = (f"🔴 <b>{fmt.e(s.name)}</b> disputed the week {week} payment for {fmt.e(site['name'])} "
                f"({fmt.e(pay['formula'])}).\nReason: {fmt.e(reason)}\nFlag #{flag['id']} opened for the RTOs.")
        return self._announce(s, site, text, dm_rtos=True)

    def _announce(self, s: Sender, site: dict, text: str, dm_rtos: bool = False) -> Result:
        """Post to the site group (or reply there if that is where the command came from)."""
        group = site.get("telegram_chat_id")
        notify = []
        if group and group != s.chat_id:
            notify.append(Outgoing(group, text, site["id"]))
        if dm_rtos or not group:
            notify += [Outgoing(uid, text, site["id"]) for uid in self._rto_chats(site["id"], exclude=s.user_id)
                       if uid != s.chat_id]
        return Result(text, site_id=site["id"], notify=notify)

    # ---- on-site reports --------------------------------------------------------------------

    def flag(self, s: Sender, args: List[str], photo: Optional[bytes] = None) -> Result:
        u = self._require(s, RTO_ROLES)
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
        text = (f"📍 <b>Site report #{flag['id']}</b> · {fmt.e(site['name'])}, {fmt.e(zones[zone_id]['name'])}\n"
                f"{fmt.e(message)}" + ("\n📷 photo attached" if photo_url else "") + f"\n— {fmt.e(s.name)}")
        return self._announce(s, site, text)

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
            "payment": lambda: self.payment(s, args), "ack": lambda: self.ack(s, args),
            "dispute": lambda: self.dispute(s, args), "flag": lambda: self.flag(s, args, photo),
            "issue": lambda: self.issue(s, args), "approve": lambda: self.approve(s, args),
            "pending": lambda: self.pending(s), "linkgroup": lambda: self.linkgroup(s, args),
        }
        fn = table.get(command)
        if fn is None:
            return Result(f"Unknown command /{fmt.e(command)}. /help lists the commands.")
        try:
            return fn()
        except BotError as exc:
            return Result(f"⚠️ {exc}")
