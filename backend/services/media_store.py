"""
Media (keyframes, clips, baseline images, source videos) lives only in the Google Cloud Storage bucket. OpenCV,
ffmpeg and Gemini need real file paths, so files are worked on in a scratch folder outside the
repository (settings.SCRATCH_DIR, in the system temp folder).
- upload(): sends a freshly written file to the bucket, then removes the scratch copy.
- ensure_local(): downloads a file from the bucket into the scratch folder when it is not there.
- ensure_source_video(): downloads a source video from GCS into SCRATCH_DIR/videos/ when not present.
- delete(): removes the bucket copy (and any scratch copy).
- clear_scratch(): empties the scratch folder (done at server start, preserving videos/ by default).
Failures raise; nothing is skipped silently.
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


def ensure_source_video(gcs_key: str, local_path: Union[str, Path]) -> Path:
    """
    Download a source video from GCS into the scratch folder if not already there.
    Returns the local path. Call before opening the video with OpenCV or ffmpeg.
    """
    local_path = Path(local_path)
    if local_path.exists() and local_path.stat().st_size > 1024 * 1024:
        return local_path
    if not gcs_key:
        raise FileNotFoundError(f"Source video file not found locally at {local_path} and no gcs_key provided.")
    blob = gcs_bucket().blob(gcs_key)
    if not blob.exists():
        raise FileNotFoundError(
            f"Source video '{gcs_key}' not found in GCS bucket '{settings.GCS_BUCKET}'."
        )
    local_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = local_path.with_name(local_path.name + ".part")
    print(f"[media_store] Downloading {gcs_key} from GCS to {local_path}...")
    blob.download_to_filename(str(tmp))
    tmp.replace(local_path)
    print(f"[media_store] Downloaded {gcs_key} ({local_path.stat().st_size // 1024 // 1024} MB)")
    return local_path


def clear_scratch(clear_videos: bool = False) -> None:
    """Empty the scratch folder (it only ever holds temporary working copies).
    Preserves videos/ by default so large downloaded source videos are retained across restarts.
    """
    root = Path(settings.SCRATCH_DIR)
    if root.exists():
        if clear_videos:
            shutil.rmtree(root, ignore_errors=True)
        else:
            for sub in root.iterdir():
                if sub.name != "videos":
                    if sub.is_dir():
                        shutil.rmtree(sub, ignore_errors=True)
                    else:
                        sub.unlink(missing_ok=True)
    root.mkdir(parents=True, exist_ok=True)
    for folder in (settings.CLIPS_DIR, settings.FRAMES_DIR, settings.BASELINES_DIR, settings.VIDEOS_DIR):
        Path(folder).mkdir(parents=True, exist_ok=True)
