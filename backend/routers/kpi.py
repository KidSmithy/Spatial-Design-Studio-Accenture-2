from typing import Optional
from fastapi import APIRouter, HTTPException, Query
from backend.models.schemas import KpiResponse
from backend.services.zone_service import zone_service

router = APIRouter()


@router.get("/kpi", response_model=KpiResponse, summary="Get Site Clearance Synthesis KPIs")
def get_kpi(zone: Optional[str] = Query("spidle", description="Zone ID: spidle | cambridge")):
    """
    Executive KPIs derived from the measured weekly timeline cache for the requested zone.
    """
    try:
        return zone_service.get_kpis(zone)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=str(exc))
