"""
Precompute the AI-merged camera notes for every Zone 1 week and month.

The Insights card combines both camera observations into one note on first view.
This script warms that Supabase-backed cache so a demo never waits on Gemini.

Run from the project root:

    venv\\Scripts\\python.exe scripts\\civil\\precompute_zone1_camera_briefings.py
"""
from __future__ import annotations

import asyncio
import datetime as dt
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.services.camera_briefing_service import camera_briefing_service
from backend.services.zone_service import zone_service

ZONE = "civil"


def _reference_date(milestones, index: int, compare: str) -> str | None:
    if compare == "week":
        return milestones[index - 1].date if index > 0 else None

    current = dt.date.fromisoformat(milestones[index].date)
    for j in range(index - 1, -1, -1):
        older = dt.date.fromisoformat(milestones[j].date)
        if (current - older).days >= 25:
            return milestones[j].date
    return milestones[0].date if index > 0 else None


async def main() -> None:
    milestones = zone_service.get_timeline(ZONE).milestones
    if not milestones:
        raise SystemExit(f"No milestones found for zone '{ZONE}'.")

    calls = 0
    failures = 0

    # Weekly checks
    for index, milestone in enumerate(milestones):
        reference = _reference_date(milestones, index, "week")
        result = await camera_briefing_service.brief(
            zone=ZONE,
            current=milestone.date,
            reference=reference,
            compare="week",
        )
        calls += 1
        failures += int(result.current.combined is None) + int(bool(result.prior and result.prior.combined is None))
        print(f"Week {milestone.week:02d} {milestone.date}  cached={result.cached}")

    # Monthly checks: the last milestone in each calendar month, compared the same way the UI does
    months = sorted({m.date[:7] for m in milestones})
    for month in months:
        in_month = [m for m in milestones if m.date.startswith(month)]
        end = in_month[-1]
        index = next(i for i, m in enumerate(milestones) if m.date == end.date)
        reference = _reference_date(milestones, index, "month")
        result = await camera_briefing_service.brief(
            zone=ZONE,
            current=end.date,
            reference=reference,
            compare="month",
        )
        calls += 1
        failures += int(result.current.combined is None) + int(bool(result.prior and result.prior.combined is None))
        print(f"Month {month} {end.date}  cached={result.cached}")

    print(f"Done: {calls} periods, {failures} side(s) without a combined note.")


if __name__ == "__main__":
    asyncio.run(main())
