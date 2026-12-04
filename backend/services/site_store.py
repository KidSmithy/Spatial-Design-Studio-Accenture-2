"""
Reads and writes the sites / weekly_progress / payments / flags / flag_updates / audit_log tables in Supabase.

The only module that queries those tables. Routers, the summary service and the Telegram bot call
these methods, so tests can pass a fake store instead (see tests/fakes.py).
"""
import datetime
from typing import Dict, List, Optional, Sequence

from postgrest.exceptions import APIError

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


PHOTO_BUCKET = "site-photos"


def is_demo_flag(f: dict) -> bool:
    """A row left over from the old demo seeding (removed); never shown anywhere."""
    return str(f.get("dedupe_key") or "").startswith("demo:")


def touched_by_person(flag: dict) -> bool:
    """A person (bot or dashboard) changed this flag's status at some point."""
    return flag.get("status_changed_by") not in (None, "system") or flag.get("resolved_by") is not None


def plan_system_sync(existing: Sequence[dict], rows: Sequence[dict]) -> dict:
    """
    How freshly detected system flags meet the stored ones (shared with the test fake):
    - new condition                 -> insert as open
    - still there, status untouched -> refresh the wording only (an acknowledged/disputed/deferred
                                       status is never reset)
    - auto-closed earlier, back now -> reopen; one a person resolved stays resolved
    - gone, still open, nobody touched it -> close automatically. Demo flags ('demo:' keys) are left alone.
    """
    by_key = {r["dedupe_key"]: r for r in existing}
    keys = {r["dedupe_key"] for r in rows}
    plan = {"insert": [], "refresh": [], "reopen": [], "close": [], "kept": 0}
    for r in rows:
        old = by_key.get(r["dedupe_key"])
        if old is None:
            plan["insert"].append(r)
        elif old["status"] != "resolved":
            plan["refresh"].append(r)
        elif touched_by_person(old):
            plan["kept"] += 1
        else:
            plan["reopen"].append(r)
    plan["close"] = [o["id"] for o in existing
                     if o["dedupe_key"] not in keys and o["status"] != "resolved" and not touched_by_person(o)
                     and not str(o["dedupe_key"]).startswith("demo:")]
    return plan


def plan_counts(plan: dict) -> dict:
    return {"open": len(plan["insert"]) + len(plan["refresh"]) + len(plan["reopen"]),
            "kept_resolved": plan["kept"], "closed": len(plan["close"])}


class SiteStore:
    def __init__(self, client=None):
        self._client = client
        self._flag_details: Optional[bool] = None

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
        """Real flags only: rows left over from the old demo seeding (dedupe_key 'demo:...') are never
        listed, so the bot, the dashboard and the AI answers show measured or reported issues only."""
        q = self.db.table("flags").select("*").eq("site_id", site_id)
        if not include_resolved:
            q = q.eq("resolved", False)
        if week is not None:
            q = q.eq("week", week)
        rows = q.order("week", desc=True).order("created_at", desc=True).execute().data
        return [f for f in rows if not is_demo_flag(f)]

    def add_flag(self, row: dict) -> dict:
        return self.db.table("flags").insert(row).execute().data[0]

    def flags_have_details(self) -> bool:
        """True once supabase/migrations/20261203000001_flag_details.sql has been run."""
        if self._flag_details is None:
            try:
                self.db.table("flags").select("details").limit(1).execute()
                self._flag_details = True
            except APIError as exc:
                if exc.code != "42703":        # anything but "column does not exist"
                    raise
                self._flag_details = False
        return self._flag_details

    def sync_system_flags(self, site_id: str, rows: Sequence[dict]) -> dict:
        """Store the current system flags (see plan_system_sync for what is kept, reopened or closed)."""
        details = any("details" in r for r in rows) and self.flags_have_details()
        if not details:      # until 20261203000001_flag_details.sql is run, the reason stays in `message`
            rows = [{k: v for k, v in r.items() if k != "details"} for r in rows]
        existing = self.db.table("flags").select("id,dedupe_key,status,status_changed_by,resolved_by") \
            .eq("site_id", site_id).eq("source", "system").execute().data
        plan = plan_system_sync(existing, rows)
        t = self.db.table("flags")
        if plan["insert"]:
            t.upsert([{**r, "status": "open"} for r in plan["insert"]], on_conflict="dedupe_key").execute()
        if plan["refresh"]:                          # wording only: the status someone set is left alone
            t.upsert(plan["refresh"], on_conflict="dedupe_key").execute()
        if plan["reopen"]:
            t.upsert([{**r, "status": "open", "resolved_at": None, "status_changed_by": "system",
                       "status_changed_at": _now()} for r in plan["reopen"]], on_conflict="dedupe_key").execute()
        if plan["close"]:
            t.update({"status": "resolved", "resolved_at": _now(), "status_changed_by": "system",
                      "status_changed_at": _now()}).in_("id", plan["close"]).execute()
        return {**plan_counts(plan), "details_stored": details}

    def get_flag(self, flag_id: int) -> Optional[dict]:
        rows = self.db.table("flags").select("*").eq("id", flag_id).execute().data
        return rows[0] if rows else None

    def update_flag(self, flag_id: int, fields: dict) -> dict:
        return self.db.table("flags").update(fields).eq("id", flag_id).execute().data[0]

    # ---- flag history (append-only) and site photos ------------------------------------------
    def add_flag_event(self, row: dict) -> dict:
        return self.db.table("flag_events").insert(row).execute().data[0]

    def list_flag_events(self, site_id: str, flag_id: Optional[int] = None, limit: int = 50) -> List[dict]:
        """Newest first. History of the old demo flags is left out, like the flags themselves."""
        demo = {f["id"] for f in self.db.table("flags").select("id").eq("site_id", site_id)
                .like("dedupe_key", "demo:%").execute().data}
        q = self.db.table("flag_events").select("*").eq("site_id", site_id)
        if flag_id is not None:
            q = q.eq("flag_id", flag_id)
        rows = q.order("id", desc=True).limit(limit + len(demo) * 10).execute().data
        return [e for e in rows if e["flag_id"] not in demo][:limit]

    def add_upload(self, row: dict) -> dict:
        return self.db.table("site_uploads").insert(row).execute().data[0]

    def list_uploads(self, site_id: str, zone_id: Optional[str] = None, flag_id: Optional[int] = None,
                     general_only: bool = False, limit: int = 50) -> List[dict]:
        """Newest first. general_only: site updates not attached to a flag."""
        q = self.db.table("site_uploads").select("*").eq("site_id", site_id)
        if zone_id is not None:
            q = q.eq("zone_id", zone_id)
        if flag_id is not None:
            q = q.eq("flag_id", flag_id)
        if general_only:
            q = q.is_("flag_id", "null")
        return q.order("id", desc=True).limit(limit).execute().data

    def list_issues(self, site_id: str, weeks: Optional[Sequence[int]] = None, limit: int = 100) -> List[dict]:
        """Issues raised from site (uploads with a week and no flag), newest first."""
        q = self.db.table("site_uploads").select("*").eq("site_id", site_id) \
            .not_.is_("week", "null").is_("flag_id", "null")
        if weeks:
            q = q.in_("week", list(weeks))
        return q.order("created_at", desc=True).limit(limit).execute().data

    def delete_seeded_issues(self, site_id: Optional[str] = None) -> List[dict]:
        """Remove the seeded demo issue(s); returns the removed rows (their photos are removed by the caller)."""
        q = self.db.table("site_uploads").delete().eq("seeded", True)
        if site_id:
            q = q.eq("site_id", site_id)
        return q.execute().data

    def remove_photos(self, paths: Sequence[str]) -> None:
        paths = [p for p in paths if p]
        if paths:
            self.db.storage.from_(PHOTO_BUCKET).remove(list(paths))

    def count_flag_photos(self, flag_ids: Sequence[int]) -> Dict[int, int]:
        if not flag_ids:
            return {}
        rows = self.db.table("site_uploads").select("flag_id").in_("flag_id", list(flag_ids)) \
            .not_.is_("storage_path", "null").execute().data
        out: Dict[int, int] = {}
        for r in rows:
            out[r["flag_id"]] = out.get(r["flag_id"], 0) + 1
        return out

    def put_photo(self, path: str, data: bytes, mime: str = "image/jpeg") -> str:
        """Store a photo in the private site-photos bucket; returns the path."""
        self.db.storage.from_(PHOTO_BUCKET).upload(path, data, {"content-type": mime, "upsert": "false"})
        return path

    def photo_urls(self, paths: Sequence[str], expires_s: int = 3600) -> Dict[str, str]:
        """Short-lived links for the dashboard (the bucket is private)."""
        paths = [p for p in paths if p]
        if not paths:
            return {}
        out = {}
        for r in self.db.storage.from_(PHOTO_BUCKET).create_signed_urls(paths, expires_s):
            url = r.get("signedURL") or r.get("signedUrl")
            if url and r.get("path"):
                out[r["path"]] = url
        return out

    # ---- Gemini usage log -----------------------------------------------------------------------
    def add_ai_query(self, row: dict) -> dict:
        return self.db.table("ai_queries").insert(row).execute().data[0]

    # ---- Lead RTO site checks (append-only; the latest row per site and week is the state) ---
    def add_site_check(self, row: dict) -> dict:
        return self.db.table("site_checks").insert(row).execute().data[0]

    def list_site_checks(self, site_id: str, week: Optional[int] = None, limit: int = 200) -> List[dict]:
        """Newest first."""
        q = self.db.table("site_checks").select("*").eq("site_id", site_id)
        if week is not None:
            q = q.eq("week", week)
        return q.order("id", desc=True).limit(limit).execute().data

    # ---- monthly claim reviews (append-only; the latest row per site and month is the state) ---
    def add_claim_review(self, row: dict) -> dict:
        return self.db.table("claim_reviews").insert(row).execute().data[0]

    def list_claim_reviews(self, site_id: str, month: Optional[str] = None, limit: int = 50) -> List[dict]:
        """Newest first."""
        q = self.db.table("claim_reviews").select("*").eq("site_id", site_id)
        if month is not None:
            q = q.eq("month", month)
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
