"""
Lead RTO site checks: on site, the Lead RTO checks the AI's latest weekly progress reading.

  verified   it matches the site (one tap)
  disputed   it does not: the RTO's own site assessment (%), a short reason and a photo (all required)

Only the site's latest week on the dashboard timeline can be checked; earlier weeks never change.

Overlay, not overwrite: the AI's reading stays in week_records / weekly_progress. apply_site_checks() is
called at the end of zone_service.get_timeline, so while a dispute stands the timeline (and everything
built on it: Insights, the KPIs, the monthly claim on the dashboard and in the bot) uses the RTO's figure
for that week, with the AI's reading kept in ai_clearance_percent and the check in site_check.
Rows are append-only (site_checks); the latest row for a site and week is the current state.
"""
import logging
import uuid
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from backend.services.site_store import SiteStore

log = logging.getLogger(__name__)

TEXT_MAX = 300
MIME_EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
METRIC_LABEL = {"huntington": "Substructure progress"}       # what "progress" means on each site


def metric_label(site_id: str) -> str:
    return METRIC_LABEL.get(site_id, "Progress")


class SiteCheckError(ValueError):
    """A refusal with a user-facing message."""


@dataclass
class LatestWeek:
    site_id: str
    week: int
    date: str
    ai_value: float                     # the AI's reading (never the RTO's)
    prev_week: Optional[int]
    prev_value: Optional[float]


def _raw_milestones(site_id: str) -> List[object]:
    from backend.services.zone_service import zone_service      # heavy (cv2, Gemini); loaded on first use
    return zone_service.get_timeline(site_id, apply_checks=False).milestones


class SiteCheckService:
    def __init__(self, store: SiteStore, milestones: Callable[[str], List[object]] = _raw_milestones):
        self.store = store
        self.milestones = milestones

    def latest(self, site_id: str) -> LatestWeek:
        ms = sorted(self.milestones(site_id), key=lambda m: m.date)
        if not ms:
            raise SiteCheckError("This site has no weekly checks yet.")
        last, prev = ms[-1], (ms[-2] if len(ms) > 1 else None)
        return LatestWeek(site_id, last.week, last.date, round(float(last.clearance_percent), 1),
                          prev.week if prev else None, round(float(prev.clearance_percent), 1) if prev else None)

    def current(self, site_id: str, week: int) -> Optional[dict]:
        rows = self.store.list_site_checks(site_id, week=week, limit=1)
        return rows[0] if rows else None

    def _row(self, w: LatestWeek, decision: str, actor_name: str, telegram_user_id: Optional[int], **extra) -> dict:
        return {"site_id": w.site_id, "week": w.week, "week_date": w.date, "metric": "progress",
                "decision": decision, "ai_value": w.ai_value, "actor_telegram_id": telegram_user_id,
                "actor_name": (actor_name or "").strip() or "Lead RTO", "source": "telegram", **extra}

    def verify(self, site_id: str, actor_name: str, telegram_user_id: Optional[int] = None,
               created_at: Optional[str] = None) -> dict:
        extra = {"created_at": created_at} if created_at else {}
        return self.store.add_site_check(self._row(self.latest(site_id), "verified", actor_name, telegram_user_id, **extra))

    def dispute(self, site_id: str, value: float, reason: str, photo: bytes, actor_name: str,
                telegram_user_id: Optional[int] = None, mime: str = "image/jpeg",
                created_at: Optional[str] = None) -> dict:
        w = self.latest(site_id)
        if not 0 <= float(value) <= 100:
            raise SiteCheckError("The site figure is a percentage between 0 and 100.")
        reason = (reason or "").strip()[:TEXT_MAX]
        if not reason:
            raise SiteCheckError("Say why the reading is wrong.")
        if not photo:
            raise SiteCheckError("A photo of the site is needed as evidence.")
        if mime not in MIME_EXT:
            raise SiteCheckError("Only JPEG, PNG or WebP photos can be stored.")
        path = f"{site_id}/site-checks/{uuid.uuid4().hex}.{MIME_EXT[mime]}"
        self.store.put_photo(path, photo, mime)
        return self.store.add_site_check(self._row(w, "disputed", actor_name, telegram_user_id,
                                                   rto_value=round(float(value), 1), reason=reason, photo_path=path,
                                                   **({"created_at": created_at} if created_at else {})))


def latest_checks(rows: List[dict]) -> Dict[str, dict]:
    """week_date -> the latest check of that week (rows newest first)."""
    out: Dict[str, dict] = {}
    for r in rows:
        out.setdefault(str(r["week_date"])[:10], r)
    return out


def apply_site_checks(site_id: str, timeline, store: Optional[SiteStore] = None):
    """The timeline with each week's latest site check attached; a standing dispute replaces the progress
    figure (the AI's stays in ai_clearance_percent). The timeline is returned unchanged on any error."""
    try:
        store = store or SiteStore()
        checks = latest_checks(store.list_site_checks(site_id))
        if not checks:
            return timeline
        urls = store.photo_urls([c["photo_path"] for c in checks.values() if c.get("photo_path")], expires_s=86400)
        timeline = timeline.model_copy(deep=True)            # the source may be cached: never change it
        for m in timeline.milestones:
            c = checks.get(m.date)
            if c is None:
                continue
            m.site_check = {k: c.get(k) for k in ("decision", "ai_value", "rto_value", "reason", "actor_name",
                                                  "source")}
            m.site_check.update(created_at=str(c["created_at"]), photo_url=urls.get(c.get("photo_path")),
                                ai_value=float(c["ai_value"]),
                                rto_value=None if c.get("rto_value") is None else float(c["rto_value"]),
                                metric_label=metric_label(site_id))
            if c["decision"] == "disputed":
                m.ai_clearance_percent = m.clearance_percent
                m.clearance_percent = float(c["rto_value"])
        return timeline
    except Exception:
        log.warning("Site checks not applied to %s's timeline", site_id, exc_info=True)
        return timeline
