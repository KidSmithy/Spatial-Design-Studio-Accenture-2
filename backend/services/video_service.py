import datetime
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict

import cv2

from backend.config import CameraConfig, settings
from backend.services import media_store


class VideoService:
    """
    Saves keyframes and clips at a given frame of a given camera. Every failure raises
    (FileNotFoundError / RuntimeError). Which frame to use is decided by VideoClock.
    """

    def __init__(self):
        self.clips_dir = Path(settings.CLIPS_DIR)
        self.frames_dir = Path(settings.FRAMES_DIR)
        self.jpeg_quality = settings.JPEG_QUALITY
        self.fourcc = cv2.VideoWriter_fourcc(*settings.VIDEO_CODEC)

    @staticmethod
    def _open(camera: CameraConfig) -> cv2.VideoCapture:
        if not camera.path.exists():
            raise FileNotFoundError(f"Source video file not found at: {camera.path}")
        cap = cv2.VideoCapture(str(camera.path))
        if not cap.isOpened():
            raise RuntimeError(f"Unable to open video source: {camera.path}")
        return cap

    @staticmethod
    def _stamp(moment: datetime.datetime) -> str:
        return moment.strftime("%Y%m%d_%H%M%S")

    @staticmethod
    def _ffmpeg() -> str:
        try:
            import imageio_ffmpeg
            return imageio_ffmpeg.get_ffmpeg_exe()
        except ImportError:
            found = shutil.which("ffmpeg")
            if found:
                return found
            raise RuntimeError("ffmpeg is required to make browser-playable clips. Run: pip install imageio-ffmpeg")

    def _to_h264(self, source: Path, target: Path) -> None:
        """Re-encode to H.264 (yuv420p, fast-start, at most 1280 px wide, no audio) so browsers can play it."""
        command = [
            self._ffmpeg(), "-y", "-loglevel", "error", "-i", str(source), "-an",
            "-vf", "scale=min(1280\\,iw):-2", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(target),
        ]
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode != 0 or not target.exists():
            target.unlink(missing_ok=True)
            raise RuntimeError(f"ffmpeg could not encode the clip: {result.stderr.strip()[-400:]}")

    def save_keyframe(self, camera: CameraConfig, frame: int, moment: datetime.datetime) -> Path:
        """Save one frame, at the video's native resolution, as JPEG named after its burned-in time."""
        path = self.frames_dir / f"{camera.id}_{self._stamp(moment)}.jpg"
        media_store.ensure_local(path)
        if path.exists() and path.stat().st_size > 10 * 1024:
            return path
        cap = self._open(camera)
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame)
        ok, image = cap.read()
        cap.release()
        if not ok or image is None:
            raise RuntimeError(f"Could not read frame {frame} of {camera.path} for {camera.id}")
        path.parent.mkdir(parents=True, exist_ok=True)
        if not cv2.imwrite(str(path), image, [int(cv2.IMWRITE_JPEG_QUALITY), self.jpeg_quality]):
            raise RuntimeError(f"Could not write keyframe {path}")
        media_store.upload(path)
        return path

    def slice_clip(self, camera: CameraConfig, frame: int, moment: datetime.datetime) -> Dict[str, Any]:
        """
        Cut CLIP_FRAMES frames centred on `frame` into the scratch clips folder, at native resolution
        and the source video's frame rate. Also saves the centre frame as the keyframe.
        """
        stamp = self._stamp(moment)
        # "_web" marks H.264 clips; older mp4v clips (not playable in browsers) are never reused
        filename = f"{camera.id}_{stamp}_web.mp4"
        clip_path = self.clips_dir / filename
        keyframe_path = self.save_keyframe(camera, frame, moment)
        base = {
            "clip_path": clip_path,
            "video_url": f"/media/clips/{filename}",
            "keyframe_path": keyframe_path,
            "keyframe_url": f"/media/frames/{keyframe_path.name}",
        }

        cap = self._open(camera)
        fps = cap.get(cv2.CAP_PROP_FPS)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        resolution = f"{width}x{height}"

        # Reuse a clip cut earlier for this exact frame (> 100 KB means it holds real frames)
        media_store.ensure_local(clip_path)
        if clip_path.exists() and clip_path.stat().st_size > 100 * 1024:
            cached = cv2.VideoCapture(str(clip_path))
            cached_frames = int(cached.get(cv2.CAP_PROP_FRAME_COUNT))
            cached.release()
            cap.release()
            if cached_frames <= 0:
                raise RuntimeError(f"Cached clip has no frames: {clip_path}")
            return {**base, "duration_seconds": round(cached_frames / fps, 2),
                    "resolution": resolution, "frames_written": cached_frames, "cached": True}

        start = max(0, min(frame - settings.CLIP_FRAMES // 2, total - settings.CLIP_FRAMES))
        count = min(settings.CLIP_FRAMES, total)
        cap.set(cv2.CAP_PROP_POS_FRAMES, start)

        # Write to a temp file, then rename, so a partial clip never looks complete
        temp_path = self.clips_dir / f"temp_raw_{filename}"
        writer = cv2.VideoWriter(str(temp_path), self.fourcc, fps, (width, height))
        written = 0
        try:
            for _ in range(count):
                ok, image = cap.read()
                if not ok or image is None:
                    break
                writer.write(image)
                written += 1
        finally:
            writer.release()
            cap.release()

        if written == 0:
            temp_path.unlink(missing_ok=True)
            raise RuntimeError(f"No frames could be read from {camera.path} at frame {start}")
        # OpenCV can only write mp4v, which browsers cannot play. Re-encode to H.264.
        web_temp = self.clips_dir / f"temp_web_{filename}"
        try:
            self._to_h264(temp_path, web_temp)
        finally:
            temp_path.unlink(missing_ok=True)
        if clip_path.exists():
            clip_path.unlink()
        web_temp.rename(clip_path)
        media_store.upload(clip_path)

        return {**base, "duration_seconds": round(written / fps, 2), "resolution": resolution,
                "frames_written": written, "cached": False}


video_service = VideoService()
