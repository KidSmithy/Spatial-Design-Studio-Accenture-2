"""
Gemini video analysis: quantify site clearance per week / month.

video1.mp4 and video2.mp4 are ~3 GB time-lapses covering a whole year (5.5 s of video = 1 day,
so ~33 min total). That is over Gemini's 2 GB upload limit, so the script:
  1. splits the video into SEGMENTS parts (e.g. 4 parts = roughly one quarter each),
  2. writes each part as its own mp4 at NATIVE resolution and uploads it to Gemini,
  3. asks Gemini to read the cleared % at every weekly checkpoint inside that part,
     telling it the cleared % at the end of the previous part so the scale stays continuous,
  4. groups the weekly readings into monthly progress.

Run from the project root:
    venv\\Scripts\\python gemini_video_analysis.py
Edit the settings below to change the video, number of parts, or model.
"""

import datetime as dt
import json
import os
import time
from pathlib import Path

import cv2
from dotenv import load_dotenv
from google import genai
from google.genai import types

# ----------------------------- settings ----------------------------- #
VIDEO = "video1.mp4"                # video1.mp4 starts 2025-10-08, video2.mp4 starts 2025-10-24
BASE_DATE = dt.date(2025, 10, 8)    # calendar date at 00:00 of VIDEO
SECONDS_PER_DAY = 5.5               # time-lapse speed: 5.5 s of video = 1 day on site
SEGMENTS = 4                        # split the video into this many parts
MAX_SEGMENTS = 1                    # test with 1 part first; set to None to run all parts
CHECKPOINT_DAYS = 7                 # 7 = weekly readings
FRAME_STEP = 15                     # keep every Nth frame (30 fps -> 2 fps); 1 = keep all frames. Resolution is never changed.
MODEL = "gemini-3.8-flash"          # same model as backend/config.py
OUT_DIR = Path("gemini_analysis_output")
# --------------------------------------------------------------------- #

PROMPT = """You are a civil engineering site-progress analyst. The attached video is a time-lapse
of a site clearance project (camera: {camera}). In this video, {spd} seconds of video = 1 day on site.
This part of the video covers {part_start} to {part_end}.

{previous}
Read the site at each checkpoint below (video timestamp = calendar date) and estimate the
CUMULATIVE share of the whole site footprint that is cleared (trees and vegetation removed,
ground stripped or graded): 0 = untouched, 100 = fully cleared. Cleared % should not go down
over time unless you can see work being undone. Be conservative: if foliage, shadow, weather or
the frame edge hides parts of the site, say so in the reasoning and lower the confidence.

Checkpoints:
{checkpoints}

Reply with a JSON list, one object per checkpoint, in order, with these keys:
date (YYYY-MM-DD), video_timestamp (mm:ss you looked at),
reasoning (3-5 sentences explaining WHY you chose this cleared_percent, based only on what you can
  see in the video at that timestamp: which areas of the site are bare/graded versus still vegetated or
  wooded, which trees or structures are gone or still standing, what machinery is where and what it is
  doing, and how this differs from the previous checkpoint. Refer to landmarks or positions in the frame
  (left, right, foreground, background) so the estimate can be checked against the footage),
cleared_percent (0-100), vegetation_remaining_percent (0-100),
trees_standing (int), active_machinery (list of strings),
work_phase (one of tree_removal, vegetation_stripping, earthmoving, trenching, grading, paving, idle, unclear),
confidence (0-1),
limitations (anything that reduced certainty: occlusion, shadow, weather, camera angle, or "none")."""

load_dotenv()
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
OUT_DIR.mkdir(exist_ok=True)

camera = "Cam 1 (elevated mast)" if "video1" in VIDEO else "Cam 2 (roadside)"
cap = cv2.VideoCapture(VIDEO)
fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
width, height = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
duration = total_frames / fps
print(f"{VIDEO}: {width}x{height}, {duration / 60:.1f} min = {duration / SECONDS_PER_DAY:.0f} days, {SEGMENTS} parts, model {MODEL}")

segment_frames = total_frames // SEGMENTS
all_checkpoints = []
previous_note = "This is the first part of the video, so the site starts from its original state."

for seg in range(SEGMENTS):
    if MAX_SEGMENTS and seg >= MAX_SEGMENTS:
        break
    first_frame = seg * segment_frames
    last_frame = total_frames if seg == SEGMENTS - 1 else first_frame + segment_frames
    part_start = BASE_DATE + dt.timedelta(days=first_frame / fps / SECONDS_PER_DAY)
    part_end = BASE_DATE + dt.timedelta(days=last_frame / fps / SECONDS_PER_DAY)

    # cut this part of the video into its own mp4 (native resolution, same duration)
    clip_path = OUT_DIR / f"{Path(VIDEO).stem}_part{seg + 1}.mp4"
    writer = cv2.VideoWriter(str(clip_path), cv2.VideoWriter_fourcc(*"mp4v"), fps / FRAME_STEP, (width, height))
    cap.set(cv2.CAP_PROP_POS_FRAMES, first_frame)
    for i in range(last_frame - first_frame):
        if i % FRAME_STEP == 0:
            ok, frame = cap.read()
            if not ok:
                break
            writer.write(frame)
        else:
            cap.grab()
    writer.release()
    size_mb = clip_path.stat().st_size / 1e6
    print(f"part {seg + 1}/{SEGMENTS}: {part_start} -> {part_end}, clip {size_mb:.0f} MB")
    if size_mb > 1900:
        raise RuntimeError(f"{clip_path} is over Gemini's 2 GB limit; increase SEGMENTS or FRAME_STEP")

    # weekly checkpoints inside this part, with timestamps relative to the start of the part
    lines = []
    d = part_start
    while d < part_end:
        t = (d - part_start).days * SECONDS_PER_DAY
        lines.append(f"- {d.isoformat()} at {int(t // 60):02d}:{int(t % 60):02d}")
        d += dt.timedelta(days=CHECKPOINT_DAYS)

    # upload the video, wait for Gemini to finish processing it, then ask the question
    video_file = client.files.upload(file=str(clip_path))
    while video_file.state.name == "PROCESSING":
        time.sleep(5)
        video_file = client.files.get(name=video_file.name)
    if video_file.state.name == "FAILED":
        raise RuntimeError(f"Gemini could not process {clip_path}")

    response = client.models.generate_content(
        model=MODEL,
        contents=[
            video_file,
            PROMPT.format(camera=camera, spd=SECONDS_PER_DAY, part_start=part_start, part_end=part_end,
                          previous=previous_note, checkpoints="\n".join(lines)),
        ],
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.1),
    )
    (OUT_DIR / f"{Path(VIDEO).stem}_part{seg + 1}_raw_response.json").write_text(response.text, encoding="utf-8")
    readings = json.loads(response.text)
    client.files.delete(name=video_file.name)

    for r in readings:
        print(f"  {r['date']} ({r.get('video_timestamp', '?')}): cleared {r['cleared_percent']}% | {r['work_phase']} | confidence {r['confidence']}")
        print(f"      why: {r.get('reasoning', '')}")
        print(f"      limits: {r.get('limitations', '')}")
    all_checkpoints.extend(readings)
    previous_note = (f"The previous part ended on {readings[-1]['date']} with {readings[-1]['cleared_percent']}% "
                     f"cleared. Keep your estimates on the same scale.")

cap.release()

# monthly progress = cleared % at the last weekly checkpoint of each month
monthly = {}
for r in all_checkpoints:
    monthly[r["date"][:7]] = r["cleared_percent"]
previous = 0.0
print("\nMonthly clearance")
for month, pct in sorted(monthly.items()):
    print(f"  {month}: {pct}% cleared (+{round(pct - previous, 1)} vs previous month)")
    previous = pct

out_file = OUT_DIR / f"{Path(VIDEO).stem}_report.json"
out_file.write_text(json.dumps({"video": VIDEO, "model": MODEL, "weekly": all_checkpoints, "monthly": monthly}, indent=2))
print(f"Saved {out_file}")
