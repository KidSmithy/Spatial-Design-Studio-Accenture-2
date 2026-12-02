"""
Reads and writes the sites / weekly_progress / payments / flags / flag_updates / audit_log tables in Supabase.

The only module that queries those tables. Routers, the summary service and the Telegram bot call
these methods, so tests can pass a fake store instead (see tests/fakes.py).
"""
import datetime
from typing import List, Optional, Sequence

from backend.services.cloud import supabase_client
from backend.services.payment_service import SiteTerms


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def terms_from_site(row: dict) -> SiteTerms:
    num = lambda v: None if v is None else float(v)
    return SiteTerms(
        site_id=row["id"], unit=row["payment_unit"], rate=float(row["rate_per_unit"]),
        currency=row["currency"], area_m2=num(row.get("area_m2")),
        area_is_placeholder=bool(row.get("area_is_placeholder", True)),
        excavation_depth_m=num(row.get("excavation_depth_m")),
    )


def _closed_by_person(flag: dict) -> bool:
    return bool(flag.get("resolved")) and (flag.get("resolved_by") is not None or bool(flag.get("resolved_by_name")))


class SiteStore:
    def __init__(self, client=None):
        self._client = client

    @property
    def db(self):
        return self._client or supabase_client()

    # ---- sites ----------------------------------------------------------------------------
    def list_sites(self) -> List[dict]:
        return self.db.table("sites").select("*").order("id").execute().data

    def get_site(self, site_id: str) -> Optional[dict]:
        rows = self.db.table("sites").select("*").eq("id", site_id).execute().data
        return rows[0] if rows else None

    def list_zones(self, site_id: str) -> List[dict]:
        return self.db.table("zones").select("*").eq("site_id", site_id).order("id").execute().data

    def list_cameras(self, site_id: str) -> List[dict]:
        return self.db.table("cameras").select("*").eq("site_id", site_id).order("id").execute().data

    # ---- weekly figures -------------------------------------------------------------------
    def list_progress(self, site_id: str, with_raw: bool = False) -> List[dict]:
        cols = "*" if with_raw else ("site_id,zone_id,week,date,progress_percent,delta_percent,quantity,unit,"
                                     "confidence_score,confidence_reasons,verdict,summary")
        return self.db.table("weekly_progress").select(cols).eq("site_id", site_id).is_("zone_id", "null") \
            .order("week").execute().data

    def get_progress(self, site_id: str, week: int) -> Optional[dict]:
        rows = self.db.table("weekly_progress").select("*").eq("site_id", site_id).is_("zone_id", "null") \
            .eq("week", week).execute().data
        return rows[0] if rows else None

    def list_payments(self, site_id: str) -> List[dict]:
        return self.db.table("payments").select("*").eq("site_id", site_id).order("week").execute().data

    def get_payment(self, site_id: str, week: int) -> Optional[dict]:
        rows = self.db.table("payments").select("*").eq("site_id", site_id).eq("week", week).execute().data
        return rows[0] if rows else None

    def update_payment(self, site_id: str, week: int, fields: dict) -> dict:
        rows = self.db.table("payments").update({**fields, "updated_at": _now()}) \
            .eq("site_id", site_id).eq("week", week).execute().data
        return rows[0]

    # ---- flags ----------------------------------------------------------------------------
    def list_flags(self, site_id: str, include_resolved: bool = False, week: Optional[int] = None) -> List[dict]:
        q = self.db.table("flags").select("*").eq("site_id", site_id)
        if not include_resolved:
            q = q.eq("resolved", False)
        if week is not None:
            q = q.eq("week", week)
        return q.order("week", desc=True).order("created_at", desc=True).execute().data

    def add_flag(self, row: dict) -> dict:
        return self.db.table("flags").insert(row).execute().data[0]

    def sync_system_flags(self, site_id: str, rows: Sequence[dict]) -> dict:
        """
        Upsert the current system flags and close earlier system flags that no longer apply.
        A flag a person resolved (resolved_by set) stays resolved; one closed automatically reopens
        if the condition comes back.
        """
        existing = self.db.table("flags").select("id,dedupe_key,resolved,resolved_by,resolved_by_name").eq("site_id", site_id) \
            .eq("source", "system").execute().data
        by_key = {r["dedupe_key"]: r for r in existing}
        keys = {r["dedupe_key"] for r in rows}
        write = [{**r, "resolved": False, "resolved_at": None} for r in rows
                 if not _closed_by_person(by_key.get(r["dedupe_key"], {}))]
        if write:
            self.db.table("flags").upsert(write, on_conflict="dedupe_key").execute()
        stale = [r["id"] for r in existing if r["dedupe_key"] not in keys and not r["resolved"]]
        if stale:
            self.db.table("flags").update({"resolved": True, "resolved_at": _now()}).in_("id", stale).execute()
        return {"open": len(write), "kept_resolved": len(rows) - len(write), "closed": len(stale)}

    def get_flag(self, flag_id: int) -> Optional[dict]:
        rows = self.db.table("flags").select("*").eq("id", flag_id).execute().data
        return rows[0] if rows else None

    def set_flag_resolved(self, flag_id: int, resolved: bool, by_id: Optional[int], by_name: Optional[str],
                          note: Optional[str]) -> dict:
        fields = {"resolved": resolved, "resolved_by": by_id if resolved else None,
                  "resolved_by_name": by_name if resolved else None, "resolution_note": note if resolved else None,
                  "resolved_at": _now() if resolved else None, "updated_at": _now()}
        return self.db.table("flags").update(fields).eq("id", flag_id).execute().data[0]

    def add_flag_update(self, row: dict) -> dict:
        return self.db.table("flag_updates").insert(row).execute().data[0]

    def list_flag_updates(self, site_id: str, flag_id: Optional[int] = None, limit: int = 50) -> List[dict]:
        """Newest first."""
        q = self.db.table("flag_updates").select("*").eq("site_id", site_id)
        if flag_id is not None:
            q = q.eq("flag_id", flag_id)
        return q.order("id", desc=True).limit(limit).execute().data

    # ---- Lead RTO whitelist (the only people who can use the bot) ---------------------------
    def get_lead_rto(self, user_id: int) -> Optional[dict]:
        rows = self.db.table("lead_rtos").select("*").eq("telegram_user_id", user_id).execute().data
        return rows[0] if rows else None

    def add_lead_rto(self, user_id: int, name: str, site_ids: Optional[Sequence[str]] = None,
                     added_by: Optional[str] = None) -> dict:
        return self.db.table("lead_rtos").upsert(
            {"telegram_user_id": user_id, "name": name, "site_ids": list(site_ids) if site_ids else None,
             "active": True, "added_by": added_by}, on_conflict="telegram_user_id").execute().data[0]

    def list_lead_rtos(self, site_id: Optional[str] = None) -> List[dict]:
        """Active lead RTOs; with site_id, only those covering that site (site_ids null = every site)."""
        rows = self.db.table("lead_rtos").select("*").eq("active", True).execute().data
        return [r for r in rows if site_id is None or not r.get("site_ids") or site_id in r["site_ids"]]

    # ---- Telegram users (old approval flow; kept for history, no longer read by the bot) ---
    def get_tg_user(self, user_id: int) -> Optional[dict]:
        rows = self.db.table("telegram_users").select("*").eq("telegram_user_id", user_id).execute().data
        return rows[0] if rows else None

    def create_tg_user(self, user_id: int, name: str, username: Optional[str]) -> dict:
        """Insert as pending if new; an existing user is returned unchanged."""
        self.db.table("telegram_users").upsert(
            {"telegram_user_id": user_id, "name": name, "username": username},
            on_conflict="telegram_user_id", ignore_duplicates=True).execute()
        return self.get_tg_user(user_id)

    def approve_tg_user(self, user_id: int, role: str, site_ids: Sequence[str], approved_by: Optional[int]) -> dict:
        row = self.db.table("telegram_users").update(
            {"role": role, "approved": True, "approved_by": approved_by, "approved_at": _now()}
        ).eq("telegram_user_id", user_id).execute().data[0]
        self.db.table("telegram_user_sites").delete().eq("telegram_user_id", user_id).execute()
        if site_ids:
            self.db.table("telegram_user_sites").insert(
                [{"telegram_user_id": user_id, "site_id": s} for s in site_ids]).execute()
        return row

    def tg_user_sites(self, user_id: int) -> List[str]:
        rows = self.db.table("telegram_user_sites").select("site_id").eq("telegram_user_id", user_id).execute().data
        return sorted(r["site_id"] for r in rows)

    def list_pending_users(self) -> List[dict]:
        return self.db.table("telegram_users").select("*").eq("approved", False).order("created_at").execute().data

    def list_site_users(self, site_id: str, roles: Sequence[str]) -> List[dict]:
        """Approved users with one of `roles` who can see the site (lead RTOs see every site)."""
        ids = [r["telegram_user_id"] for r in
               self.db.table("telegram_user_sites").select("telegram_user_id").eq("site_id", site_id).execute().data]
        users = self.db.table("telegram_users").select("*").eq("approved", True).in_("role", list(roles)).execute().data
        return [u for u in users if u["role"] == "lead_rto" or u["telegram_user_id"] in ids]


    # ---- audit trail ----------------------------------------------------------------------
    def list_audit(self, site_id: str, limit: int = 100) -> List[dict]:
        return self.db.table("audit_log").select("*").eq("site_id", site_id) \
            .order("id", desc=True).limit(limit).execute().data

    def append_audit(self, row: dict) -> dict:
        return self.db.table("audit_log").insert(row).execute().data[0]


site_store = SiteStore()
