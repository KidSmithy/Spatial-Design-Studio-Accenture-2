import logging
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

from backend.models.site_schemas import (AuditEntryOut, FlagActionIn, FlagActionOut, FlagOut, FlagUpdateOut,
                                         PaymentsResponse, RtoCallOut, SiteOut, WeekSummaryResponse)
from backend.services.flag_service import FlagError, FlagService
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


def _flag_json(f: dict, names: Dict[int, Optional[str]], flags: FlagService) -> dict:
    if f.get("created_by") is not None and f["created_by"] not in names:
        names[f["created_by"]] = flags.creator_name(f)
    return {**f, "created_at": str(f["created_at"]),
            "resolved_at": str(f["resolved_at"]) if f.get("resolved_at") else None,
            "created_by_name": names.get(f.get("created_by"))}


def _update_json(u: dict) -> dict:
    return {**u, "created_at": str(u["created_at"])}


@router.get("/sites/{site_id}/flags", response_model=List[FlagOut],
            summary="Flags for a site: anomalies, obstructions, on-site reports and disputes")
def site_flags(site_id: str, include_resolved: bool = Query(False),
               svc: SummaryService = Depends(get_summary_service)):
    _call(svc._site, site_id)
    flags, names = FlagService(svc.store), {}
    return [_flag_json(f, names, flags) for f in svc.store.list_flags(site_id, include_resolved)]


@router.get("/sites/{site_id}/flag-updates", response_model=List[FlagUpdateOut],
            summary="Recent resolves, reopens and comments on this site's flags, from Telegram and the dashboard")
def site_flag_updates(site_id: str, limit: int = Query(50, ge=1, le=200),
                      svc: SummaryService = Depends(get_summary_service)):
    _call(svc._site, site_id)
    return [_update_json(u) for u in svc.store.list_flag_updates(site_id, limit=limit)]


@router.get("/sites/{site_id}/flags/{flag_id}/updates", response_model=List[FlagUpdateOut],
            summary="One flag's conversation, oldest first")
def flag_thread(site_id: str, flag_id: int, svc: SummaryService = Depends(get_summary_service)):
    flags = FlagService(svc.store)
    try:
        return [_update_json(u) for u in flags.thread(flags.get(site_id, flag_id))]
    except FlagError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


def get_notifier():
    """Overridden in tests; sends the Telegram messages for a dashboard action."""
    from backend.telegram_bot.notify import push
    return push


@router.post("/sites/{site_id}/flags/{flag_id}/{action}", response_model=FlagActionOut,
             summary="Resolve, reopen or comment on a flag from the dashboard; the site's RTOs are told on Telegram")
async def flag_action(site_id: str, flag_id: int, action: Literal["resolve", "reopen", "comment"], body: FlagActionIn,
                      svc: SummaryService = Depends(get_summary_service), notifier=Depends(get_notifier)):
    flags = FlagService(svc.store)
    verb = {"resolve": "resolved", "reopen": "reopened", "comment": "comment"}[action]
    try:
        flag = await run_in_threadpool(flags.get, site_id, flag_id)
        out = await run_in_threadpool(flags.act, flag, verb, body.author, "dashboard", body.note)
    except FlagError as exc:
        status = 404 if "no flag" in str(exc) else 409 if "already" in str(exc) else 400
        raise HTTPException(status_code=status, detail=str(exc))
    try:
        sent = await notifier(svc.store, out.notices)
    except Exception:                      # Telegram down: the action is saved anyway
        log.warning("Could not send flag update to Telegram", exc_info=True)
        sent = []
    flag_out = await run_in_threadpool(_flag_json, out.flag, {}, flags)
    return {"flag": flag_out, "update": _update_json(out.update), "notified": len(sent)}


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
