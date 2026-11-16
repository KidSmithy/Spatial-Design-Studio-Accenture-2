from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query

from backend.models.site_schemas import AuditEntryOut, FlagOut, PaymentsResponse, SiteOut, WeekSummaryResponse
from backend.services.summary_service import NotFound, SummaryService, summary_service

router = APIRouter()


def get_summary_service() -> SummaryService:
    """Overridden in tests with a fake store."""
    return summary_service


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except NotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/sites", response_model=List[SiteOut], summary="All sites with their latest week, open flags and totals")
def list_sites(svc: SummaryService = Depends(get_summary_service)):
    return svc.sites()


@router.get("/sites/{site_id}/payments", response_model=PaymentsResponse,
            summary="Week-by-week payment table (quantity × rate = amount) with confidence and anomaly flags")
def site_payments(site_id: str, svc: SummaryService = Depends(get_summary_service)):
    return _call(svc.payments, site_id)


@router.get("/sites/{site_id}/flags", response_model=List[FlagOut],
            summary="Flags for a site: anomalies, obstructions, on-site reports and disputes")
def site_flags(site_id: str, include_resolved: bool = Query(False),
               svc: SummaryService = Depends(get_summary_service)):
    _call(svc._site, site_id)
    return [{**f, "created_at": str(f["created_at"])} for f in svc.store.list_flags(site_id, include_resolved)]


@router.post("/sites/{site_id}/flags/refresh",
             summary="Recompute this site's system flags (velocity, payment mismatch, obstruction) from stored data")
def refresh_site_flags(site_id: str, svc: SummaryService = Depends(get_summary_service)):
    return _call(svc.refresh_flags, site_id)


@router.get("/sites/{site_id}/weeks/{week}/summary", response_model=WeekSummaryResponse,
            summary="One week: progress, confidence with reasons, payment, flags and camera evidence")
def week_summary(site_id: str, week: int, svc: SummaryService = Depends(get_summary_service)):
    return _call(svc.week, site_id, week)


@router.get("/sites/{site_id}/audit", response_model=List[AuditEntryOut],
            summary="The site's Telegram audit trail, newest first (read-only)")
def site_audit(site_id: str, limit: int = Query(100, ge=1, le=500), svc: SummaryService = Depends(get_summary_service)):
    _call(svc._site, site_id)
    return [{**r, "created_at": str(r["created_at"])} for r in svc.store.list_audit(site_id, limit)]
