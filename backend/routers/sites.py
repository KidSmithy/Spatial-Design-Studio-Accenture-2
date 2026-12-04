import logging
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool

from backend.models.site_schemas import (AuditEntryOut, ClaimOut, ClaimReviewIn, ClaimReviewResult, FlagActionIn,
                                         FlagActionOut, FlagEventOut, FlagHistoryOut, FlagOut, IssueOut, PaymentsResponse,
                                         RtoCallOut, SiteOut, UploadOut, WeekSummaryResponse, ZoneOut)
from backend.services.claim_service import ClaimError, ClaimService
from backend.services.flag_service import FlagError, FlagService
from backend.services.issue_service import IssueService
from backend.services.summary_service import NotFound, SummaryService, summary_service

log = logging.getLogger(__name__)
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


def _s(v):
    return str(v) if v is not None else None


def _week_dates(store, site_id: str) -> Dict[int, str]:
    """week number -> that week's date in weekly_progress (what a flag's week refers to)."""
    return {p["week"]: str(p["date"]) for p in store.list_progress(site_id)}


def _flag_json(f: dict, flags: FlagService, names: Dict[int, Optional[str]], photos: Dict[int, int],
               week_dates: Optional[Dict[int, str]] = None) -> dict:
    if f.get("created_by") is not None and f["created_by"] not in names:
        names[f["created_by"]] = flags.creator_name(f)
    if week_dates is None:
        week_dates = _week_dates(flags.store, f["site_id"])
    return {**f, "week_date": week_dates.get(f.get("week")), "created_at": str(f["created_at"]),
            "resolved_at": _s(f.get("resolved_at")),
            "status_changed_at": _s(f.get("status_changed_at")), "deferred_until": _s(f.get("deferred_until")),
            "status": f.get("status", "resolved" if f.get("resolved") else "open"),
            "created_by_name": names.get(f.get("created_by")), "photo_count": photos.get(f["id"], 0)}


def _event_json(ev: dict) -> dict:
    return {**ev, "created_at": str(ev["created_at"]), "deferred_until": _s(ev.get("deferred_until"))}


def _uploads_json(store, rows: List[dict]) -> List[dict]:
    urls = store.photo_urls([r["storage_path"] for r in rows if r.get("storage_path")])
    return [{**r, "created_at": str(r["created_at"]), "url": urls.get(r.get("storage_path"))} for r in rows]


@router.get("/sites/{site_id}/zones", response_model=List[ZoneOut], summary="The site's zones (for filters)")
def site_zones(site_id: str, svc: SummaryService = Depends(get_summary_service)):
    _call(svc._site, site_id)
    return svc.store.list_zones(site_id)


@router.get("/sites/{site_id}/flags", response_model=List[FlagOut],
            summary="Flags for a site with their status, filterable by zone")
def site_flags(site_id: str, include_resolved: bool = Query(False), zone_id: Optional[str] = Query(None),
               svc: SummaryService = Depends(get_summary_service)):
    _call(svc._site, site_id)
    flags = FlagService(svc.store)
    rows = [f for f in svc.store.list_flags(site_id, include_resolved) if zone_id is None or f.get("zone_id") == zone_id]
    photos = svc.store.count_flag_photos([f["id"] for f in rows])
    names: Dict[int, Optional[str]] = {}
    week_dates = _week_dates(svc.store, site_id)
    return [_flag_json(f, flags, names, photos, week_dates) for f in rows]


@router.get("/sites/{site_id}/flags/{flag_id}/history", response_model=FlagHistoryOut,
            summary="One flag's status changes, notes and photos (Telegram and dashboard), oldest first")
def flag_history(site_id: str, flag_id: int, svc: SummaryService = Depends(get_summary_service)):
    flags = FlagService(svc.store)
    try:
        flag = flags.get(site_id, flag_id)
    except FlagError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return {"events": [_event_json(e) for e in flags.events(flag)], "uploads": _uploads_json(svc.store, flags.uploads(flag))}


@router.get("/sites/{site_id}/flag-events", response_model=List[FlagEventOut],
            summary="Recent flag activity on the site, newest first")
def site_flag_events(site_id: str, limit: int = Query(50, ge=1, le=200),
                     svc: SummaryService = Depends(get_summary_service)):
    _call(svc._site, site_id)
    return [_event_json(e) for e in svc.store.list_flag_events(site_id, limit=limit)]


def get_issue_service(svc: SummaryService = Depends(get_summary_service)) -> IssueService:
    """Overridden in tests."""
    return IssueService(svc.store)


@router.get("/sites/{site_id}/issues", response_model=List[IssueOut],
            summary="Issues the Lead RTO raised from site (photo + comment via Telegram), newest first")
def site_issues(site_id: str, week: Optional[List[int]] = Query(None, description="One or more weeks; all when left out"),
                svc: SummaryService = Depends(get_summary_service), issues: IssueService = Depends(get_issue_service)):
    _call(svc._site, site_id)
    return issues.issues(site_id, week)


@router.get("/sites/{site_id}/uploads", response_model=List[UploadOut],
            summary="Photos and notes from site, newest first (general_only: not attached to a flag)")
def site_uploads(site_id: str, zone_id: Optional[str] = Query(None), general_only: bool = Query(False),
                 limit: int = Query(50, ge=1, le=200), svc: SummaryService = Depends(get_summary_service)):
    _call(svc._site, site_id)
    return _uploads_json(svc.store, svc.store.list_uploads(site_id, zone_id=zone_id, general_only=general_only, limit=limit))


@router.post("/sites/{site_id}/uploads", response_model=UploadOut,
             summary="Add a photo from the dashboard, to a flag (e.g. before resolving) or as a site update")
async def add_upload(site_id: str, file: UploadFile = File(...), author: str = Form(..., min_length=1, max_length=80),
                     flag_id: Optional[int] = Form(None), zone_id: Optional[str] = Form(None),
                     drawing_ref: Optional[str] = Form(None), note: Optional[str] = Form(None),
                     svc: SummaryService = Depends(get_summary_service)):
    _call(svc._site, site_id)
    flags = FlagService(svc.store)
    data = await file.read()
    try:
        flag = await run_in_threadpool(flags.get, site_id, flag_id) if flag_id is not None else None
        row = await run_in_threadpool(lambda: flags.add_photo(
            site_id, data, author, "dashboard", mime=file.content_type or "", zone_id=zone_id or None, flag=flag,
            note=note, drawing=drawing_ref or None))
    except FlagError as exc:
        raise HTTPException(status_code=404 if "no flag" in str(exc) else 400, detail=str(exc))
    return _uploads_json(svc.store, [row])[0]


def get_notifier():
    """Overridden in tests; sends the Telegram messages for a dashboard action."""
    from backend.telegram_bot.notify import push
    return push


@router.post("/sites/{site_id}/flags/{flag_id}/{action}", response_model=FlagActionOut,
             summary="Acknowledge, dispute, defer, resolve, reopen or note a flag; the site's Lead RTOs are told on Telegram")
async def flag_action(site_id: str, flag_id: int,
                      action: Literal["acknowledge", "dispute", "defer", "resolve", "reopen", "note"],
                      body: FlagActionIn, svc: SummaryService = Depends(get_summary_service),
                      notifier=Depends(get_notifier)):
    flags = FlagService(svc.store)
    try:
        flag = await run_in_threadpool(flags.get, site_id, flag_id)
        out = await run_in_threadpool(lambda: flags.act(flag, action, body.author, "dashboard", reason=body.reason,
                                                        corrected_value=body.corrected_value,
                                                        deferred_until=body.deferred_until))
    except FlagError as exc:
        msg = str(exc)
        status = 404 if "no flag" in msg else 409 if "; it cannot be" in msg else 400
        raise HTTPException(status_code=status, detail=msg)
    try:
        sent = await notifier(svc.store, out.notices)
    except Exception:                      # Telegram down: the action is saved anyway
        log.warning("Could not send flag update to Telegram", exc_info=True)
        sent = []
    photos = svc.store.count_flag_photos([flag_id])
    flag_out = await run_in_threadpool(_flag_json, out.flag, flags, {}, photos)
    return {"flag": flag_out, "event": _event_json(out.event), "notified": len(sent)}


# ---- monthly claim: what the bot's /finance shows, and the Lead RTO's recommend / question ---------

def get_claim_service(svc: SummaryService = Depends(get_summary_service)) -> ClaimService:
    """Overridden in tests with fake scans."""
    return ClaimService(svc.store)


def get_claim_notifier():
    """Overridden in tests; tells the site's Lead RTOs on Telegram about a dashboard review."""
    from backend.telegram_bot.notify import push_claim
    return push_claim


def _review_json(r: dict) -> dict:
    return {**{k: r.get(k) for k in ("id", "month", "decision", "reason", "actor_name", "source")},
            "basis": r.get("basis") or "site",
            "amount_sgd": float(r["amount_sgd"]), "created_at": str(r["created_at"])}


def _claim_json(c) -> dict:
    f = c.financials
    return {
        "site_id": c.site_id, "month": c.month, "months": c.months,
        "period_start": c.start.date, "period_end": c.end.date, "start_week": c.start.week, "end_week": c.end.week,
        "in_progress": c.in_progress, "total_sgd": f.earned_this_month_sgd, "is_simulated": f.is_simulated,
        "ai_total_sgd": c.ai_total, "basis": c.basis,
        "tasks": [{k: getattr(t, k) for k in ("id", "label", "contract_price_sgd", "start_pct", "end_pct",
                                              "progress_pts", "earned_sgd", "dipped")} for t in f.tasks],
        "review": _review_json(c.review) if c.review else None,
        "changed_since_review": c.changed_since_review,
        "reviews": [_review_json(r) for r in c.reviews],
    }


def _site_or_404(svc: SummaryService, site_id: str) -> dict:
    site = svc.store.get_site(site_id)
    if site is None:
        raise HTTPException(status_code=404, detail=f"Unknown site '{site_id}'")
    return site


@router.get("/sites/{site_id}/claim", response_model=ClaimOut,
            summary="The monthly contractor claim (latest month by default) and the Lead RTO's reviews of it")
def site_claim(site_id: str, month: Optional[str] = Query(None, pattern=r"^\d{4}-\d{2}$"),
               svc: SummaryService = Depends(get_summary_service), claims: ClaimService = Depends(get_claim_service)):
    _site_or_404(svc, site_id)
    try:
        return _claim_json(claims.claim(site_id, month))
    except ClaimError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/sites/{site_id}/claim/{month}/review", response_model=ClaimReviewResult,
             summary="Recommend or question a month's claim from the dashboard; the site's Lead RTOs are told")
async def review_claim(site_id: str, month: str, body: ClaimReviewIn,
                       svc: SummaryService = Depends(get_summary_service),
                       claims: ClaimService = Depends(get_claim_service), notifier=Depends(get_claim_notifier)):
    site = _site_or_404(svc, site_id)
    try:
        c = await run_in_threadpool(lambda: claims.review(site_id, month, body.decision, body.author, "dashboard",
                                                          reason=body.reason, basis=body.basis))
    except ClaimError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    try:
        sent = await notifier(svc.store, site, c)
    except Exception:                      # Telegram down: the review is saved anyway
        log.warning("Could not send the claim review to Telegram", exc_info=True)
        sent = []
    return {"claim": _claim_json(c), "notified": len(sent)}


@router.post("/sites/{site_id}/flags/refresh",
             summary="Recompute this site's system flags (velocity, payment mismatch, obstruction) from stored data")
def refresh_site_flags(site_id: str, svc: SummaryService = Depends(get_summary_service)):
    return _call(svc.refresh_flags, site_id)


@router.get("/sites/{site_id}/rto-call", response_model=RtoCallOut,
            summary="Whether an RTO is needed on this site and exactly why: every open flag with what is not completed")
def site_rto_call(site_id: str, svc: SummaryService = Depends(get_summary_service)):
    return _call(svc.rto_call, site_id)


@router.get("/sites/{site_id}/weeks/{week}/summary", response_model=WeekSummaryResponse,
            summary="One week: progress, confidence with reasons, payment, flags and camera evidence")
def week_summary(site_id: str, week: int, svc: SummaryService = Depends(get_summary_service)):
    return _call(svc.week, site_id, week)


@router.get("/sites/{site_id}/audit", response_model=List[AuditEntryOut],
            summary="The site's Telegram audit trail, newest first (read-only)")
def site_audit(site_id: str, limit: int = Query(100, ge=1, le=500), svc: SummaryService = Depends(get_summary_service)):
    _call(svc._site, site_id)
    return [{**r, "created_at": str(r["created_at"])} for r in svc.store.list_audit(site_id, limit)]
