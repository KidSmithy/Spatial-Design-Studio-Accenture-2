"""
The two-way flag workflow, shared by the Telegram bot and the dashboard API.

A flag (system anomaly, obstruction or on-site report) can be resolved with a note, reopened or
commented on, from Telegram or from the dashboard. Every action is stored in flag_updates, so the
flag carries its own conversation, and every action returns the Telegram messages to send to the
site's other RTOs (the caller delivers them; this module does no network I/O).

A flag a person resolved stays resolved when system flags are recomputed (site_store.sync_system_flags).
"""
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from backend.services.site_store import SiteStore

ACTIONS = ("comment", "resolved", "reopened")
SOURCES = ("telegram", "dashboard")
NOTE_MAX = 500
RTO_ROLES = ("lead_rto", "rto")


class FlagError(Exception):
    """A refusal with a user-facing reason (unknown flag, already resolved, empty comment...)."""


@dataclass
class Notice:
    """One Telegram message to an RTO about a flag update."""
    chat_id: int
    flag: dict
    update: dict
    site_name: str


@dataclass
class Outcome:
    flag: dict
    update: dict
    notices: List[Notice] = field(default_factory=list)


class FlagService:
    def __init__(self, store: SiteStore):
        self.store = store

    def get(self, site_id: Optional[str], flag_id: int) -> dict:
        flag = self.store.get_flag(flag_id)
        if flag is None or (site_id is not None and flag["site_id"] != site_id):
            raise FlagError(f"There is no flag #{flag_id}" + (f" on this site." if site_id else "."))
        return flag

    def thread(self, flag: dict, limit: int = 50) -> List[dict]:
        """Updates on one flag, oldest first."""
        return list(reversed(self.store.list_flag_updates(flag["site_id"], flag_id=flag["id"], limit=limit)))

    def creator_name(self, flag: dict) -> Optional[str]:
        if flag.get("created_by") is None:
            return None
        u = self.store.get_tg_user(flag["created_by"])
        return u["name"] if u else None

    def act(self, flag: dict, action: str, author_name: str, source: str, note: Optional[str] = None,
            telegram_user_id: Optional[int] = None) -> Outcome:
        if action not in ACTIONS or source not in SOURCES:
            raise FlagError("Unknown action.")
        author_name = (author_name or "").strip()[:80]
        if not author_name:
            raise FlagError("Say who you are (a name) before posting.")
        note = (note or "").strip()[:NOTE_MAX] or None
        if action == "comment" and not note:
            raise FlagError("A comment needs some text.")
        if action == "resolved" and flag["resolved"]:
            raise FlagError(f"Flag #{flag['id']} is already resolved"
                            + (f" by {flag['resolved_by_name']}." if flag.get("resolved_by_name") else "."))
        if action == "reopened" and not flag["resolved"]:
            raise FlagError(f"Flag #{flag['id']} is already open.")

        if action in ("resolved", "reopened"):
            flag = self.store.set_flag_resolved(flag["id"], action == "resolved", telegram_user_id, author_name, note)
        update = self.store.add_flag_update({
            "flag_id": flag["id"], "site_id": flag["site_id"], "action": action, "note": note,
            "author_name": author_name, "telegram_user_id": telegram_user_id, "source": source})
        return Outcome(flag, update, self.notices(flag, update, exclude=telegram_user_id))

    def notices(self, flag: dict, update: dict, exclude: Optional[int] = None) -> List[Notice]:
        """Everyone approved for the flag's site (lead RTOs see every site), except the author."""
        site = self.store.get_site(flag["site_id"]) or {"name": flag["site_id"]}
        users = self.store.list_site_users(flag["site_id"], RTO_ROLES)
        return [Notice(u["telegram_user_id"], flag, update, site["name"])
                for u in users if u["telegram_user_id"] != exclude]

    def reported(self, flag: dict, author_id: int, author_name: str) -> Tuple[dict, List[Notice]]:
        """A new on-site report from Telegram: log it as the thread's first entry and tell the site's RTOs."""
        update = {"flag_id": flag["id"], "site_id": flag["site_id"], "action": "comment", "note": flag["message"],
                  "author_name": author_name, "telegram_user_id": author_id, "source": "telegram", "new_report": True}
        return update, self.notices(flag, update, exclude=author_id)
