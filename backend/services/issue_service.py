"""
Issues the Lead RTO raises from site: a photo and a comment sent to the Telegram bot for one zone.

An issue is stored as a site_uploads row with a week and no flag (migration 20261210000001_site_issues.sql):
  week       the project week of the message date: the site's week 1 date (first weekly check on the
             dashboard timeline) is week 1; BASELINE (6 Oct 2026, Zone 4's week 1) when the timeline is unknown
  week_date  that week's check date, the date the dashboard timeline uses for the week
The photo is downloaded from Telegram by the bot (Bot API getFile) and kept in the private site-photos
bucket; the dashboard only ever gets short-lived signed links from this backend, never a Telegram file
URL (those contain the bot token).
"""
import datetime
import time
import uuid
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from backend.services.site_store import SiteStore

BASELINE = datetime.date(2026, 10, 6)          # week 1 of the project (Zone 4) when a site's timeline is unknown
PHOTO_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
URL_SECONDS = 24 * 3600                        # signed photo links last a day, so an open page keeps them
SITE_TZ = datetime.timezone(datetime.timedelta(hours=8))   # Singapore: the week is counted on the site's date

_WEEK_ONE: Dict[str, Tuple[float, Optional[datetime.date]]] = {}


class IssueError(ValueError):
    """A refusal with a user-facing message (no photo, no comment, unsupported image)."""


def week_one_from_timeline(site_id: str) -> Optional[datetime.date]:
    """The date of the site's week 1 on the dashboard timeline, cached for ten minutes; None if unknown."""
    hit = _WEEK_ONE.get(site_id)
    if hit and hit[0] > time.time():
        return hit[1]
    try:
        from backend.services.zone_service import zone_service      # heavy (cv2, Gemini); loaded on first use
        ms = sorted(zone_service.get_timeline(site_id, apply_checks=False).milestones, key=lambda m: m.week)
        day = datetime.date.fromisoformat(str(ms[0].date)[:10]) - datetime.timedelta(weeks=ms[0].week - 1) if ms else None
    except Exception:
        day = None
    _WEEK_ONE[site_id] = (time.time() + 600, day)
    return day


def week_for(day: datetime.date, week_one: Optional[datetime.date]) -> Tuple[int, datetime.date]:
    """(week number, that week's check date) for a message sent on `day`. Days before week 1 count as week 1."""
    start = week_one or BASELINE
    week = max(1, (day - start).days // 7 + 1)
    return week, start + datetime.timedelta(weeks=week - 1)


class IssueService:
    def __init__(self, store: SiteStore, week_one: Callable[[str], Optional[datetime.date]] = week_one_from_timeline):
        self.store = store
        self.week_one = week_one

    def week_for(self, site_id: str, day: datetime.date) -> Tuple[int, datetime.date]:
        return week_for(day, self.week_one(site_id))

    def week_date(self, site_id: str, week: int) -> datetime.date:
        return (self.week_one(site_id) or BASELINE) + datetime.timedelta(weeks=week - 1)

    def raise_issue(self, site_id: str, comment: str, photo: Optional[bytes], mime: str, actor_name: str,
                    sent_at: datetime.datetime, telegram_user_id: Optional[int] = None,
                    telegram_file_id: Optional[str] = None, week: Optional[int] = None,
                    photo_required: bool = True) -> dict:
        """Save an issue (a discrepancy found on site) for the week the message was sent in, or for `week` when
        the Lead RTO picked one. A photo is required unless photo_required is False (a note for the audit trail)."""
        comment = (comment or "").strip()
        if not photo and photo_required:
            raise IssueError("Send a photo of the issue.")
        if not comment:
            raise IssueError("Add a short comment about what is wrong.")
        ext = PHOTO_TYPES.get(mime) if photo else None
        if photo and ext is None:
            raise IssueError("Only JPEG, PNG or WebP photos can be stored.")
        if sent_at.tzinfo is None:
            sent_at = sent_at.replace(tzinfo=datetime.timezone.utc)
        if week is None:
            week, week_date = self.week_for(site_id, sent_at.astimezone(SITE_TZ).date())
        else:
            week_date = self.week_date(site_id, week)
        path = self.store.put_photo(f"{site_id}/issues/{uuid.uuid4().hex}.{ext}", photo, mime) if photo else None
        return self.store.add_upload({
            "site_id": site_id, "note": comment[:1000], "storage_path": path, "mime_type": mime if photo else None,
            "size_bytes": len(photo) if photo else None, "telegram_file_id": telegram_file_id if photo else None,
            "uploaded_by": telegram_user_id,
            "uploaded_by_name": (actor_name or "").strip() or "Lead RTO", "source": "telegram",
            "week": week, "week_date": week_date.isoformat(), "created_at": sent_at.isoformat(),
        })

    def issues(self, site_id: str, weeks: Optional[Sequence[int]] = None) -> List[dict]:
        """The site's issues (newest first) with signed photo links."""
        rows = self.store.list_issues(site_id, weeks)
        urls = self.store.photo_urls([r.get("storage_path") for r in rows], expires_s=URL_SECONDS)
        return [{
            "id": r["id"], "zone_id": r["site_id"], "week": r["week"], "week_date": str(r.get("week_date") or ""),
            "comment": r.get("note") or "", "image_url": urls.get(r.get("storage_path")),
            "created_at": str(r["created_at"]), "source": r.get("source") or "telegram",
            "seeded": bool(r.get("seeded")),
        } for r in rows]
