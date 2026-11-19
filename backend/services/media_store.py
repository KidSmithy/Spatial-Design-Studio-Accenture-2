"""
Media (keyframes, clips, baseline images) lives only in the Google Cloud Storage bucket. OpenCV,
ffmpeg and Gemini need real file paths, so files are worked on in a scratch folder outside the
repository (settings.SCRATCH_DIR, in the system temp folder). Nothing there is kept:
- upload(): sends a freshly written file to the bucket, then removes the scratch copy.
- ensure_local(): downloads a file from the bucket into the scratch folder when it is not there.
  Call it before reading a path that came from another function.
- delete(): removes the bucket copy (and any scratch copy).
- clear_scratch(): empties the scratch folder (done at server start).
Failures raise; nothing is skipped silently. The raw source videos (video1.mp4 ...) are not media
here: they stay as local files and are never uploaded or removed.
"""
import fnmatch
import mimetypes
import shutil
from pathlib import Path
from typing import List, Union

from backend.config import settings
from backend.services.cloud import gcs_bucket


def key_of(path: Union[str, Path]) -> str:
    """Bucket path of a file in the scratch folder, e.g. 'frames/spidle/spidle_2025-10-01.jpg'."""
    return Path(path).resolve().relative_to(Path(settings.SCRATCH_DIR).resolve()).as_posix()


def _path_of(key: str) -> Path:
    return Path(settings.SCRATCH_DIR) / key


def upload(path: Union[str, Path]) -> None:
    """Send the file to the bucket, then remove the scratch copy. Use ensure_local() to read it again."""
    path = Path(path)
    blob = gcs_bucket().blob(key_of(path))
    blob.upload_from_filename(str(path), content_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream")
    path.unlink(missing_ok=True)


def ensure_local(path: Union[str, Path]) -> bool:
    """True if the file is in the scratch folder afterwards (already there, or downloaded just now)."""
    path = Path(path)
    if path.exists():
        return True
    blob = gcs_bucket().blob(key_of(path))
    if not blob.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    blob.download_to_filename(str(tmp))
    tmp.replace(path)
    return True


def exists(path: Union[str, Path]) -> bool:
    """True if the file is in the bucket."""
    return gcs_bucket().blob(key_of(path)).exists()


def find(directory: Union[str, Path], pattern: str) -> List[Path]:
    """Scratch paths (sorted) of bucket files directly inside `directory` whose name matches `pattern`."""
    prefix = key_of(directory) + "/"
    names = []
    for blob in gcs_bucket().list_blobs(prefix=prefix):
        name = blob.name[len(prefix):]
        if "/" not in name and fnmatch.fnmatch(name, pattern):
            names.append(name)
    return [Path(directory) / name for name in sorted(names)]


def delete(path: Union[str, Path]) -> None:
    path = Path(path)
    path.unlink(missing_ok=True)
    blob = gcs_bucket().blob(key_of(path))
    if blob.exists():
        blob.delete()


def clear_scratch() -> None:
    """Empty the scratch folder (it only ever holds temporary working copies)."""
    root = Path(settings.SCRATCH_DIR)
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    root.mkdir(parents=True, exist_ok=True)
    for folder in (settings.CLIPS_DIR, settings.FRAMES_DIR, settings.BASELINES_DIR):
        Path(folder).mkdir(parents=True, exist_ok=True)
