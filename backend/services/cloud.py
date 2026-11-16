"""
The two cloud connections, created on first use so local mode never imports or contacts either.

- Supabase (Postgres): measured records, clocks, uploaded-baseline index, saved AI briefings.
- Google Cloud Storage: keyframes, clips and uploaded baseline images, under the same relative
  paths as backend/media/ (for example frames/cam1_20251008_114931.jpg).

STORAGE_BACKEND=local (the default) never touches the network. STORAGE_BACKEND=supabase needs
SUPABASE_URL, SUPABASE_SERVICE_KEY, GCS_BUCKET and GCP_PROJECT_ID, and a Google login for the
bucket (`gcloud auth application-default login`). A missing setting raises, it is never skipped.
"""
from functools import lru_cache

from backend.config import settings

BACKENDS = ("local", "supabase")


class CloudConfigError(RuntimeError):
    """STORAGE_BACKEND=supabase but something needed to reach the cloud is missing or wrong."""


def use_cloud() -> bool:
    if settings.STORAGE_BACKEND not in BACKENDS:
        raise CloudConfigError(f"STORAGE_BACKEND must be one of {BACKENDS}, got {settings.STORAGE_BACKEND!r}.")
    return settings.STORAGE_BACKEND == "supabase"


def _require(**values: str) -> None:
    missing = [name for name, value in values.items() if not value]
    if missing:
        raise CloudConfigError(f"STORAGE_BACKEND=supabase needs {', '.join(missing)} in .env.")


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
