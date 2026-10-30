from fastapi import APIRouter
from backend.models.schemas import KpiResponse
from backend.services.timeline_service import timeline_service

router = APIRouter()


@router.get("/kpi", response_model=KpiResponse, summary="Get Site Clearance Synthesis KPIs")
def get_kpi():
    """
    Executive KPIs derived from the measured weekly timeline cache, the project config and the
    video files. Returns 503 if the cache has not been built (python -m backend.build_timeline).
    """
    return timeline_service.get_kpis()
