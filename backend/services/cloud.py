"""
The two cloud connections, created on first use.

- Supabase (Postgres): measured records, clocks, uploaded-baseline index, saved AI briefings.
- Google Cloud Storage: keyframes, clips and uploaded baseline images, under paths such as
  frames/cam1_20251008_114931.jpg.

Both are required: SUPABASE_URL, SUPABASE_SERVICE_KEY, GCS_BUCKET and GCP_PROJECT_ID, plus a Google
login for the bucket (`gcloud auth application-default login`). A missing setting raises, it is never skipped.
"""
from functools import lru_cache
from typing import List

from backend.config import settings


class CloudConfigError(RuntimeError):
    """Something needed to reach Supabase or Google Cloud Storage is missing or wrong."""


def missing_settings() -> List[str]:
    """Names (never values) of the required settings that are empty."""
    required = {
        "SUPABASE_URL": settings.SUPABASE_URL,
        "SUPABASE_SERVICE_KEY": settings.SUPABASE_SERVICE_KEY,
        "GCS_BUCKET": settings.GCS_BUCKET,
        "GCP_PROJECT_ID": settings.GCP_PROJECT_ID,
    }
    return [name for name, value in required.items() if not value]


def require_settings() -> None:
    missing = missing_settings()
    if missing:
        raise CloudConfigError(f"Supabase and Google Cloud Storage are required. Missing in .env: {', '.join(missing)}.")


def _require(**values: str) -> None:
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise CloudConfigError(f"Supabase and Google Cloud Storage are required. Missing in .env: {', '.join(missing)}.")


@lru_cache(maxsize=1)
def supabase_client():
    _require(SUPABASE_URL=settings.SUPABASE_URL, SUPABASE_SERVICE_KEY=settings.SUPABASE_SERVICE_KEY)
    from supabase import create_client
    return create_client(settings.SUPABASE_URL, settings.SUPABASE_SERVICE_KEY)


@lru_cache(maxsize=1)
def gcs_bucket():
    _require(GCS_BUCKET=settings.GCS_BUCKET, GCP_PROJECT_ID=settings.GCP_PROJECT_ID)
    import google.auth
    from google.cloud import storage
    credentials, _ = google.auth.default(quota_project_id=settings.GCP_PROJECT_ID)
    return storage.Client(project=settings.GCP_PROJECT_ID, credentials=credentials).bucket(settings.GCS_BUCKET)
