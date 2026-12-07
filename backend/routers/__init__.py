# backend/routers/__init__.py
from .kpi import router as kpi_router
from .timeline import router as timeline_router
from .clips import router as clips_router
from .insights import router as insights_router
from .baseline import router as baseline_router
from .sites import router as sites_router
from .telegram import router as telegram_router
from .volumetrics import router as volumetrics_router

__all__ = ["kpi_router", "timeline_router", "clips_router", "insights_router", "baseline_router", "sites_router", "telegram_router", "volumetrics_router"]
