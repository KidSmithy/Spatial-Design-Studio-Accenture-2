"""
Keeps backend/media/ and the Google Cloud Storage bucket in step. The local folder is always the
working copy (OpenCV, ffmpeg and Gemini read local paths); the bucket is the lasting, shared copy.

In local mode every function here does nothing. In cloud mode:
- upload(): called right after a frame, clip or baseline image is written locally.
- ensure_local(): called before a local file is read; downloads it from the bucket if this machine
  does not have it yet (a fresh laptop or server).
- delete(): removes the bucket copy when the local one is deleted on purpose.
Failures raise; nothing is skipped silently.
"""
import mimetypes
from pathlib import Path
from typing import Union

from backend.config import settings
from backend.services.cloud import gcs_bucket, use_cloud


def key_of(path: Union[str, Path]) -> str:
    """Bucket path of a file under backend/media/, e.g. 'frames/spidle/spidle_2025-10-01.jpg'."""
    return Path(path).resolve().relative_to(Path(settings.MEDIA_DIR).resolve()).as_posix()


def upload(path: Union[str, Path]) -> None:
    if not use_cloud():
        return
    path = Path(path)
    blob = gcs_bucket().blob(key_of(path))
    blob.upload_from_filename(str(path), content_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream")


def ensure_local(path: Union[str, Path]) -> bool:
    """True if the file is on this machine afterwards (already there, or downloaded just now)."""
    path = Path(path)
    if path.exists():
        return True
    if not use_cloud():
        return False
    blob = gcs_bucket().blob(key_of(path))
    if not blob.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    blob.download_to_filename(str(tmp))
    tmp.replace(path)
    return True


def delete(path: Union[str, Path]) -> None:
    if not use_cloud():
        return
    blob = gcs_bucket().blob(key_of(path))
    if blob.exists():
        blob.delete()
