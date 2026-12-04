"""In-memory stand-in for backend.services.site_store.SiteStore: same methods, no Supabase."""
import itertools
from typing import Dict, List, Optional, Sequence

from backend.services.site_store import plan_counts, plan_system_sync


class FakeStore:
    def __init__(self, sites=(), progress=(), payments=(), flags=(), audit=()):
        self.sites = {s["id"]: dict(s) for s in sites}
        self.progress = [dict(p) for p in progress]
        self.payments = [dict(p) for p in payments]
        self.flags = [dict(f) for f in flags]
        self.audit = [dict(a) for a in audit]
        self.flag_events, self.uploads, self.photos = [], [], {}
        self._ids = itertools.count(1000)

    def list_sites(self) -> List[dict]:
        return [self.sites[k] for k in sorted(self.sites)]

    def get_site(self, site_id: str) -> Optional[dict]:
        return self.sites.get(site_id)

    def list_zones(self, site_id: str) -> List[dict]:
        cams = {1: "cam1", 2: "cam2"} if site_id == "demo" else {}
        return [{"id": f"{site_id}-z{i}", "site_id": site_id, "name": f"Zone {i}", "camera_id": cams.get(i)}
                for i in range(1, 6)]

    def list_progress(self, site_id: str, with_raw: bool = False) -> List[dict]:
        return sorted((p for p in self.progress if p["site_id"] == site_id), key=lambda p: p["week"])

    def get_progress(self, site_id: str, week: int) -> Optional[dict]:
        return next((p for p in self.progress if p["site_id"] == site_id and p["week"] == week), None)

    def list_payments(self, site_id: str) -> List[dict]:
        return sorted((p for p in self.payments if p["site_id"] == site_id), key=lambda p: p["week"])

    def get_payment(self, site_id: str, week: int) -> Optional[dict]:
        return next((p for p in self.payments if p["site_id"] == site_id and p["week"] == week), None)

    def update_payment(self, site_id: str, week: int, fields: dict) -> dict:
        p = self.get_payment(site_id, week)
        p.update(fields)
        return p

    def list_flags(self, site_id: str, include_resolved: bool = False, week: Optional[int] = None) -> List[dict]:
        return [f for f in self.flags if f["site_id"] == site_id and (include_resolved or not f["resolved"])
                and (week is None or f.get("week") == week)
                and not str(f.get("dedupe_key") or "").startswith("demo:")]      # as SiteStore.list_flags

    def add_flag(self, row: dict) -> dict:
        row = {"id": next(self._ids), "status": "open", "created_at": "2026-01-01T00:00:00+00:00",
               "zone_id": None, "photo_url": None, "created_by": None, "status_changed_by": None,
               "resolved_by": None, **row}
        row["resolved"] = row["status"] == "resolved"          # the database trigger does this
        self.flags.append(row)
        return row

    def sync_system_flags(self, site_id: str, rows: Sequence[dict]) -> dict:
        existing = [f for f in self.flags if f["site_id"] == site_id and f.get("source") == "system"]
        by_key = {f["dedupe_key"]: f for f in existing}
        plan = plan_system_sync(existing, rows)
        for r in plan["insert"]:
            self.add_flag({**r, "status": "open"})
        for r in plan["refresh"]:
            by_key[r["dedupe_key"]].update(r)
        for r in plan["reopen"]:
            self.update_flag(by_key[r["dedupe_key"]]["id"], {**r, "status": "open", "status_changed_by": "system"})
        for fid in plan["close"]:
            self.update_flag(fid, {"status": "resolved", "status_changed_by": "system"})
        return {**plan_counts(plan), "details_stored": True}

    def get_flag(self, flag_id: int) -> Optional[dict]:
        return next((f for f in self.flags if f["id"] == flag_id), None)

    def update_flag(self, flag_id: int, fields: dict) -> dict:
        f = self.get_flag(flag_id)
        f.update(fields)
        f["resolved"] = f["status"] == "resolved"
        return f

    def add_flag_event(self, row: dict) -> dict:
        row = {"id": next(self._ids), "created_at": "2026-01-02T00:00:00+00:00", "reason": None,
               "corrected_value": None, "deferred_until": None, "actor_telegram_id": None, **row}
        self.flag_events.append(row)
        return row

    def list_flag_events(self, site_id: str, flag_id: Optional[int] = None, limit: int = 50) -> List[dict]:
        rows = [u for u in self.flag_events if u["site_id"] == site_id and (flag_id is None or u["flag_id"] == flag_id)]
        return sorted(rows, key=lambda u: -u["id"])[:limit]

    def add_upload(self, row: dict) -> dict:
        row = {"id": next(self._ids), "created_at": "2026-01-02T00:00:00+00:00", "zone_id": None, "flag_id": None,
               "flag_event_id": None, "drawing_ref": None, "note": None, "storage_path": None, **row}
        self.uploads.append(row)
        return row

    def list_uploads(self, site_id: str, zone_id=None, flag_id=None, general_only=False, limit: int = 50) -> List[dict]:
        rows = [u for u in self.uploads if u["site_id"] == site_id and (zone_id is None or u["zone_id"] == zone_id)
                and (flag_id is None or u["flag_id"] == flag_id) and (not general_only or u["flag_id"] is None)]
        return sorted(rows, key=lambda u: -u["id"])[:limit]

    def list_issues(self, site_id: str, weeks=None, limit: int = 100) -> List[dict]:
        rows = [u for u in self.uploads if u["site_id"] == site_id and u.get("week") is not None
                and u["flag_id"] is None and (not weeks or u["week"] in weeks)]
        return sorted(rows, key=lambda u: (u["created_at"], u["id"]), reverse=True)[:limit]

    def count_flag_photos(self, flag_ids) -> Dict[int, int]:
        out: Dict[int, int] = {}
        for u in self.uploads:
            if u["flag_id"] in flag_ids and u["storage_path"]:
                out[u["flag_id"]] = out.get(u["flag_id"], 0) + 1
        return out

    def put_photo(self, path: str, data: bytes, mime: str = "image/jpeg") -> str:
        self.photos[path] = data
        return path

    def photo_urls(self, paths, expires_s: int = 3600) -> Dict[str, str]:
        return {p: f"https://signed.example/{p}" for p in paths if p}

    def add_site_check(self, row: dict) -> dict:
        if not hasattr(self, "site_checks"):
            self.site_checks = []
        row = {"id": next(self._ids), "created_at": "2026-01-02T00:00:00+00:00", "rto_value": None, "reason": None,
               "photo_path": None, "actor_telegram_id": None, "metric": "progress", "source": "telegram", **row}
        self.site_checks.append(row)
        return row

    def list_site_checks(self, site_id: str, week: Optional[int] = None, limit: int = 200) -> List[dict]:
        rows = [r for r in getattr(self, "site_checks", []) if r["site_id"] == site_id and (week is None or r["week"] == week)]
        return sorted(rows, key=lambda r: -r["id"])[:limit]

    def add_claim_review(self, row: dict) -> dict:
        if not hasattr(self, "claim_reviews"):
            self.claim_reviews = []
        row = {"id": next(self._ids), "created_at": "2026-01-02T00:00:00+00:00", "reason": None,
               "actor_telegram_id": None, "period_start": None, "period_end": None, **row}
        self.claim_reviews.append(row)
        return row

    def list_claim_reviews(self, site_id: str, month: Optional[str] = None, limit: int = 50) -> List[dict]:
        rows = [r for r in getattr(self, "claim_reviews", []) if r["site_id"] == site_id and (month is None or r["month"] == month)]
        return sorted(rows, key=lambda r: -r["id"])[:limit]

    def add_ai_query(self, row: dict) -> dict:
        if not hasattr(self, "ai_queries"):
            self.ai_queries = []
        self.ai_queries.append(row)
        return row

    # Lead RTO whitelist -----------------------------------------------------------------------
    def get_lead_rto(self, user_id: int) -> Optional[dict]:
        return getattr(self, "lead_rtos", {}).get(user_id)

    def add_lead_rto(self, user_id: int, name: str, site_ids=None, added_by=None) -> dict:
        if not hasattr(self, "lead_rtos"):
            self.lead_rtos = {}
        self.lead_rtos[user_id] = {"telegram_user_id": user_id, "name": name,
                                   "site_ids": list(site_ids) if site_ids else None, "active": True,
                                   "added_by": added_by}
        return self.lead_rtos[user_id]

    def list_lead_rtos(self, site_id: Optional[str] = None) -> List[dict]:
        return [r for r in getattr(self, "lead_rtos", {}).values() if r["active"]
                and (site_id is None or not r["site_ids"] or site_id in r["site_ids"])]

    # Telegram users -------------------------------------------------------------------------
    tg_users: dict
    tg_sites: dict

    def _tg(self):
        if not hasattr(self, "tg_users"):
            self.tg_users, self.tg_sites = {}, {}

    def get_tg_user(self, user_id: int) -> Optional[dict]:
        self._tg()
        return self.tg_users.get(user_id)

    def create_tg_user(self, user_id: int, name: str, username: Optional[str]) -> dict:
        self._tg()
        self.tg_users.setdefault(user_id, {"telegram_user_id": user_id, "name": name, "username": username,
                                           "role": None, "approved": False, "created_at": "2026-01-01"})
        return self.tg_users[user_id]

    def approve_tg_user(self, user_id: int, role: str, site_ids, approved_by) -> dict:
        self._tg()
        self.tg_users[user_id].update(role=role, approved=True, approved_by=approved_by)
        self.tg_sites[user_id] = list(site_ids)
        return self.tg_users[user_id]

    def tg_user_sites(self, user_id: int) -> List[str]:
        self._tg()
        return sorted(self.tg_sites.get(user_id, []))

    def list_pending_users(self) -> List[dict]:
        self._tg()
        return [u for u in self.tg_users.values() if not u["approved"]]

    def list_site_users(self, site_id: str, roles) -> List[dict]:
        self._tg()
        return [u for u in self.tg_users.values() if u["approved"] and u["role"] in roles
                and (u["role"] == "lead_rto" or site_id in self.tg_sites.get(u["telegram_user_id"], []))]


    def list_audit(self, site_id: str, limit: int = 100) -> List[dict]:
        return sorted((a for a in self.audit if a.get("site_id") == site_id), key=lambda a: -a["id"])[:limit]

    def append_audit(self, row: dict) -> dict:
        row = {"id": next(self._ids), "created_at": "2026-01-01T00:00:00+00:00", "payload": {}, **row}
        self.audit.append(row)
        return row


def demo_store() -> FakeStore:
    """One site, three weeks: 0% -> 10% -> 40% (a +30 spike), week 2 issued at an outdated amount."""
    site = {"id": "demo", "name": "Demo Site", "description": None, "use_case": "clearance", "payment_unit": "m2",
            "rate_per_unit": 100, "currency": "SGD", "area_m2": 10_000, "area_is_placeholder": True,
            "excavation_depth_m": None, "start_date": "2025-01-01", "end_date": "2025-01-15"}
    obstructed = [{"code": "OCCLUDED", "penalty": 20, "message": "Camera 2: view obstructed", "camera_id": "cam2"},
                  {"code": "SINGLE_SOURCE", "penalty": 15, "message": "Only one camera reading counted (no cross-check)",
                   "camera_id": None}]
    raw = {"arbitration": {"included_cameras": ["cam1"], "reasoning": "cam2 hidden by a truck"},
           "readings": [{"camera_id": "cam1", "camera_label": "Camera 1", "frame_url": "/media/frames/a.jpg",
                         "measurement": {"clearance_percent": 40.0, "evidence": "bare soil", "change_since_previous_week": "more"}},
                        {"camera_id": "cam2", "camera_label": "Camera 2", "frame_url": "/media/frames/b.jpg",
                         "measurement": {"clearance_percent": 0.0, "evidence": "truck", "change_since_previous_week": "n/a"}}]}
    progress = [
        {"site_id": "demo", "zone_id": None, "week": 1, "date": "2025-01-01", "progress_percent": 0, "delta_percent": 0,
         "quantity": 0, "unit": "m2", "confidence_score": 100, "confidence_reasons": [], "verdict": "CONCURRENT_AGREEMENT",
         "summary": "w1", "raw": {}},
        {"site_id": "demo", "zone_id": None, "week": 2, "date": "2025-01-08", "progress_percent": 10, "delta_percent": 10,
         "quantity": 1000, "unit": "m2", "confidence_score": 100, "confidence_reasons": [], "verdict": "CONCURRENT_AGREEMENT",
         "summary": "w2", "raw": {}},
        {"site_id": "demo", "zone_id": None, "week": 3, "date": "2025-01-15", "progress_percent": 40, "delta_percent": 30,
         "quantity": 3000, "unit": "m2", "confidence_score": 65, "confidence_reasons": obstructed, "verdict": "SINGLE_SOURCE",
         "summary": "w3", "raw": raw},
    ]
    payments = [
        {"site_id": "demo", "week": 1, "quantity": 0, "unit": "m2", "rate": 100, "amount": 0, "currency": "SGD", "status": "draft"},
        {"site_id": "demo", "week": 2, "quantity": 500, "unit": "m2", "rate": 100, "amount": 50_000, "currency": "SGD",
         "status": "issued", "issued_at": "2025-01-09T00:00:00+00:00"},
        {"site_id": "demo", "week": 3, "quantity": 3000, "unit": "m2", "rate": 100, "amount": 300_000, "currency": "SGD", "status": "draft"},
    ]
    return FakeStore(sites=[site], progress=progress, payments=payments)
