"""
Baselines supplied by a person. A camera's baseline is normally its first usable frame in the
footage. When someone uploads an image for a camera here, that image is used as the baseline
instead, and `anchor_percent` says how much of the site it already counts as cleared (0 for an
untouched site).

Images are re-encoded as JPEG and stored under media/baselines with a timestamped name, so a new
upload never collides with a cached copy in the browser. The metadata lives in one JSON file, or in
the uploaded_baselines table in cloud mode (the image is then also kept in the Google Cloud bucket).
"""
import datetime
import io
import json
import os
from pathlib import Path
from typing import Dict, Optional

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

from backend.config import settings
from backend.services import media_store
from backend.services.cloud import supabase_client, use_cloud


class BaselineError(ValueError):
    """The upload cannot be used as a baseline."""


class UploadedBaseline(BaseModel):
    camera_id: str
    filename: str
    url: str
    anchor_percent: float = Field(ge=0, le=100)
    original_name: str
    uploaded_at: str
    width: int
    height: int


class BaselineStore:
    def __init__(self, directory: Path, index_file: Path):
        self.directory = Path(directory)
        self.index_file = Path(index_file)

    def _load(self) -> Dict[str, UploadedBaseline]:
        if use_cloud():
            rows = supabase_client().table("uploaded_baselines").select("camera_id,baseline").execute().data
            try:
                return {row["camera_id"]: UploadedBaseline.model_validate(row["baseline"]) for row in rows}
            except ValueError as exc:
                raise BaselineError(f"The uploaded_baselines table holds an unreadable row ({exc}).") from exc
        if not self.index_file.exists():
            return {}
        try:
            raw = json.loads(self.index_file.read_text(encoding="utf-8"))
            return {cid: UploadedBaseline.model_validate(item) for cid, item in raw.items()}
        except (ValueError, AttributeError) as exc:
            raise BaselineError(f"{self.index_file} is unreadable ({exc}). Delete it to clear uploaded baselines.") from exc

    def _save(self, items: Dict[str, UploadedBaseline]) -> None:
        if use_cloud():
            table = supabase_client().table("uploaded_baselines")
            stored = {row["camera_id"] for row in table.select("camera_id").execute().data}
            for camera_id in stored - set(items):
                table.delete().eq("camera_id", camera_id).execute()
            if items:
                table.upsert([{"camera_id": k, "baseline": v.model_dump()} for k, v in items.items()]).execute()
            return
        self.index_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.index_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({k: v.model_dump() for k, v in items.items()}, indent=2), encoding="utf-8")
        os.replace(tmp, self.index_file)

    def get(self, camera_id: str) -> Optional[UploadedBaseline]:
        return self._load().get(camera_id)

    def all(self) -> Dict[str, UploadedBaseline]:
        return self._load()

    def path_of(self, item: UploadedBaseline) -> Path:
        """Local path of the image, fetched from the bucket first if this machine does not have it."""
        path = self.directory / item.filename
        media_store.ensure_local(path)
        return path

    def save(self, camera_id: str, data: bytes, anchor_percent: float, original_name: str) -> UploadedBaseline:
        if camera_id not in {c.id for c in settings.get_all_cameras()}:
            raise BaselineError(f"Unknown camera '{camera_id}'.")
        if not 0 <= anchor_percent <= 100:
            raise BaselineError("anchor_percent must be between 0 and 100.")
        if not data:
            raise BaselineError("The upload is empty.")
        if len(data) > settings.MAX_BASELINE_UPLOAD_BYTES:
            raise BaselineError(f"The image is larger than {settings.MAX_BASELINE_UPLOAD_BYTES // (1024 * 1024)} MB.")
        try:
            image = Image.open(io.BytesIO(data))
            image.load()
        except (UnidentifiedImageError, OSError) as exc:
            raise BaselineError(f"The upload is not a readable image ({exc}).") from exc

        stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{camera_id}_baseline_{stamp}.jpg"
        self.directory.mkdir(parents=True, exist_ok=True)
        image.convert("RGB").save(self.directory / filename, format="JPEG", quality=settings.JPEG_QUALITY)
        media_store.upload(self.directory / filename)

        items = self._load()
        previous = items.get(camera_id)
        items[camera_id] = UploadedBaseline(
            camera_id=camera_id, filename=filename, url=f"/media/baselines/{filename}",
            anchor_percent=anchor_percent, original_name=original_name or "upload",
            uploaded_at=datetime.datetime.now().isoformat(timespec="seconds"),
            width=image.width, height=image.height,
        )
        self._save(items)
        if previous is not None:
            (self.directory / previous.filename).unlink(missing_ok=True)
            media_store.delete(self.directory / previous.filename)
        return items[camera_id]

    def remove(self, camera_id: str) -> bool:
        items = self._load()
        previous = items.pop(camera_id, None)
        if previous is None:
            return False
        self._save(items)
        (self.directory / previous.filename).unlink(missing_ok=True)
        media_store.delete(self.directory / previous.filename)
        return True


baseline_store = BaselineStore(settings.BASELINES_DIR, settings.BASELINES_FILE)
