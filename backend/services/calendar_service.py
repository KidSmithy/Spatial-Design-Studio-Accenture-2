import datetime
from typing import Any

from backend.config import settings


class CalendarService:
    """Date parsing and the reference moment sampled for each date. Footage coverage comes from VideoClock."""

    def parse_date(self, date_input: Any) -> datetime.date:
        """Parse YYYY-MM-DD or MM/DD/YYYY (or a date/datetime). Raises ValueError otherwise."""
        if isinstance(date_input, datetime.datetime):
            return date_input.date()
        if isinstance(date_input, datetime.date):
            return date_input
        if isinstance(date_input, str):
            clean_str = date_input.strip()
            try:
                return datetime.date.fromisoformat(clean_str)
            except ValueError:
                pass
            parts = clean_str.split("/")
            if len(parts) == 3:
                try:
                    return datetime.date(int(parts[2]), int(parts[0]), int(parts[1]))
                except ValueError:
                    pass
        raise ValueError(f"Unrecognised date {date_input!r}; use YYYY-MM-DD or MM/DD/YYYY")

    def reference_datetime(self, day: datetime.date) -> datetime.datetime:
        """The moment sampled for a calendar date: REFERENCE_TIME on that date."""
        at = datetime.datetime.strptime(settings.REFERENCE_TIME, "%H:%M").time()
        return datetime.datetime.combine(day, at)


calendar_service = CalendarService()
