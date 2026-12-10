"""
The Lead RTO flag workflow, shared by the Telegram bot and the dashboard API.

Status flow:  open -> acknowledged -> disputed / deferred -> resolved   (reopen: resolved -> open)

  acknowledge  from open, disputed or deferred (back to "we're on it")
  dispute      the AI reading is wrong: a reason (and, from the dashboard, a corrected value 0-100 %)
  defer        cannot be fixed yet: a reason and an expected date (today or later)
  resolve      fixed: one confirmed tap (a note is optional)

The Telegram bot offers only resolve, defer and dispute; each one shows on the dashboard's Insights.
  reopen       a resolved flag comes back to open
  note         a comment; no status change

Every action is one row in flag_events (append-only: who, when, from -> to, reason). Photos are rows in
site_uploads with the file in the private site-photos bucket. The corrected value is the RTO's claim
and is stored next to the AI reading; it never overwrites the measurement.

The caller delivers the returned Telegram notices; this module does no network I/O except storage.
"""
import datetime
import re
import uuid
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from backend.services.site_store import SiteStore

STATUSES = ("open", "acknowledged", "disputed", "deferred", "resolved")
TRANSITIONS: Dict[str, Tuple[Tuple[str, ...], Optional[str]]] = {
    "acknowledge": (("open", "disputed", "deferred"), "acknowledged"),
    "dispute": (("open", "acknowledged", "deferred"), "disputed"),
    "defer": (("open", "acknowledged", "disputed"), "deferred"),
    "resolve": (("open", "acknowledged", "disputed", "deferred"), "resolved"),
    "reopen": (("resolved",), "open"),
    "note": (STATUSES, None),
}
SOURCES = ("telegram", "dashboard")
TEXT_MAX = 500
EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
DRAWING_RE = re.compile(r"\b((?:DWG|DRG|DRAWING|ITEM)[\s#:.-]*[A-Z0-9][A-Z0-9./-]*)", re.IGNORECASE)


class FlagError(Exception):
    """A refusal with a user-facing reason (wrong status, missing reason or photo, unknown flag...)."""


@dataclass
class Notice:
    """One Telegram message to a Lead RTO about a flag."""
    chat_id: int
    flag: dict
    event: dict
    site_name: str


@dataclass
class Outcome:
    flag: dict
    event: dict
    notices: List[Notice] = field(default_factory=list)


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def actions_for(status: str) -> List[str]:
    """Status-changing actions open to a flag in this status, in workflow order."""
    return [a for a, (frm, to) in TRANSITIONS.items() if to and status in frm]


def drawing_ref(text: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Pull a drawing / item number out of a note: 'DWG-104 crack at slab' -> ('DWG-104', 'crack at slab')."""
    if not text:
        return None, text
    m = DRAWING_RE.search(text)
    if not m:
        return None, text.strip() or None
    rest = (text[:m.start()] + text[m.end():]).strip(" ,;:-") or None
    return re.sub(r"\s+", "-", m.group(1).strip()).upper(), rest


class FlagService:
    def __init__(self, store: SiteStore):
        self.store = store

    # ---- reading ---------------------------------------------------------------------------
    def get(self, site_id: Optional[str], flag_id: int) -> dict:
        flag = self.store.get_flag(flag_id)
        if flag is None or (site_id is not None and flag["site_id"] != site_id):
            raise FlagError(f"There is no flag #{flag_id}" + (" on this site." if site_id else "."))
        return flag

    def events(self, flag: dict, limit: int = 100) -> List[dict]:
        """Oldest first."""
        return list(reversed(self.store.list_flag_events(flag["site_id"], flag_id=flag["id"], limit=limit)))

    def uploads(self, flag: dict, limit: int = 50) -> List[dict]:
        """Oldest first."""
        return list(reversed(self.store.list_uploads(flag["site_id"], flag_id=flag["id"], limit=limit)))

    def photo_count(self, flag: dict) -> int:
        return self.store.count_flag_photos([flag["id"]]).get(flag["id"], 0)

    def creator_name(self, flag: dict) -> Optional[str]:
        if flag.get("created_by") is None:
            return None
        u = self.store.get_lead_rto(flag["created_by"])
        return u["name"] if u else None

    # ---- acting ----------------------------------------------------------------------------
    def act(self, flag: dict, action: str, actor_name: str, source: str, reason: Optional[str] = None,
            corrected_value: Optional[float] = None, deferred_until=None,
            telegram_user_id: Optional[int] = None, today: Optional[datetime.date] = None,
            now: Optional[str] = None) -> Outcome:
        if action not in TRANSITIONS or source not in SOURCES:
            raise FlagError("Unknown action.")
        actor_name = (actor_name or "").strip()[:80]
        if not actor_name:
            raise FlagError("Say who you are (a name) before acting on a flag.")
        reason = (reason or "").strip()[:TEXT_MAX] or None
        frm, to = TRANSITIONS[action]
        status = flag["status"]
        if status not in frm:
            raise FlagError(f"Flag #{flag['id']} is {status}; it cannot be {_past(action)} now.")

        fields = {}
        if action == "dispute":
            if not reason:
                raise FlagError("A dispute needs a reason (why the AI reading is wrong).")
            if corrected_value is not None and not 0 <= float(corrected_value) <= 100:
                raise FlagError("The corrected value is a percentage between 0 and 100.")
            fields = {"dispute_reason": reason, "corrected_value": corrected_value}
        elif action == "defer":
            if not reason:
                raise FlagError("Deferring needs a reason (why it cannot be fixed yet).")
            until = _date(deferred_until)
            if until is None:
                raise FlagError("Deferring needs an expected date.")
            if until < (today or datetime.date.today()):
                raise FlagError("The expected date cannot be in the past.")
            deferred_until = until.isoformat()
            fields = {"deferred_until": deferred_until, "defer_reason": reason}
        elif action == "resolve":                     # one confirmed tap; a note is optional
            fields = {"resolution_note": reason, "resolved_by": telegram_user_id, "resolved_at": now or _now()}
        elif action == "reopen":
            fields = {"resolved_by": None, "resolved_at": None}
        elif action == "note" and not reason:
            raise FlagError("A note needs some text.")

        if to is not None:
            flag = self.store.update_flag(flag["id"], {**fields, "status": to, "status_changed_by": actor_name,
                                                       "status_changed_at": now or _now()})
        event = self.store.add_flag_event({
            "flag_id": flag["id"], "site_id": flag["site_id"], "action": action, "from_status": status,
            "to_status": to, "reason": reason,
            "corrected_value": corrected_value if action == "dispute" else None,
            "deferred_until": deferred_until if action == "defer" else None,
            "actor_telegram_id": telegram_user_id, "actor_name": actor_name, "source": source,
            **({"created_at": now} if now else {})})
        return Outcome(flag, event, self.notices(flag, event, exclude=telegram_user_id))

    def add_photo(self, site_id: str, data: bytes, actor_name: str, source: str, *, mime: str = "image/jpeg",
                  zone_id: Optional[str] = None, flag: Optional[dict] = None, note: Optional[str] = None,
                  drawing: Optional[str] = None, telegram_user_id: Optional[int] = None,
                  telegram_file_id: Optional[str] = None) -> dict:
        """Store a photo (and its note) for a flag or as a general site update."""
        if mime not in EXT:
            raise FlagError("Only JPEG, PNG or WebP photos can be stored.")
        if len(data) > 10 * 1024 * 1024:
            raise FlagError("That photo is larger than 10 MB.")
        if flag is not None:
            site_id, zone_id = flag["site_id"], zone_id or flag.get("zone_id")
        if drawing is None:
            drawing, note = drawing_ref(note)
        path = f"{site_id}/{datetime.date.today():%Y-%m}/{uuid.uuid4().hex}.{EXT[mime]}"
        self.store.put_photo(path, data, mime)
        return self.store.add_upload({
            "site_id": site_id, "zone_id": zone_id, "flag_id": flag["id"] if flag else None,
            "drawing_ref": drawing or None, "note": (note or "").strip()[:TEXT_MAX] or None, "storage_path": path,
            "mime_type": mime, "size_bytes": len(data), "telegram_file_id": telegram_file_id,
            "uploaded_by": telegram_user_id, "uploaded_by_name": actor_name, "source": source})

    def add_site_note(self, site_id: str, note: str, actor_name: str, source: str, *, zone_id: Optional[str] = None,
                      drawing: Optional[str] = None, telegram_user_id: Optional[int] = None) -> dict:
        """A text-only site update (no photo, no flag)."""
        if drawing is None:
            drawing, note = drawing_ref(note)
        if not (note or "").strip():
            raise FlagError("A site update needs a note or a photo.")
        return self.store.add_upload({
            "site_id": site_id, "zone_id": zone_id, "drawing_ref": drawing or None, "note": note.strip()[:TEXT_MAX],
            "uploaded_by": telegram_user_id, "uploaded_by_name": actor_name, "source": source})

    # ---- who hears about it -----------------------------------------------------------------
    def notices(self, flag: dict, event: dict, exclude: Optional[int] = None) -> List[Notice]:
        """Every active Lead RTO covering the flag's site, except the person who acted."""
        site = self.store.get_site(flag["site_id"]) or {"name": flag["site_id"]}
        return [Notice(u["telegram_user_id"], flag, event, site["name"])
                for u in self.store.list_lead_rtos(flag["site_id"]) if u["telegram_user_id"] != exclude]

    def reported(self, flag: dict, author_id: int, author_name: str) -> Tuple[dict, List[Notice]]:
        """A new on-site report from Telegram: tell the site's other Lead RTOs (nothing is stored here)."""
        event = {"flag_id": flag["id"], "site_id": flag["site_id"], "action": "report", "reason": flag["message"],
                 "actor_name": author_name, "actor_telegram_id": author_id, "source": "telegram"}
        return event, self.notices(flag, event, exclude=author_id)


def _past(action: str) -> str:
    return {"acknowledge": "acknowledged", "dispute": "disputed", "defer": "deferred", "resolve": "resolved",
            "reopen": "reopened", "note": "noted"}[action]


def _date(value) -> Optional[datetime.date]:
    if value is None or value == "":
        return None
    if isinstance(value, datetime.date):
        return value
    try:
        return datetime.date.fromisoformat(str(value)[:10])
    except ValueError:
        raise FlagError("The date must look like 2026-12-15.")
