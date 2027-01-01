"""ICS feed parsing for TrainingPeaks workouts and Google Calendar busy blocks."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Protocol
from urllib.parse import unquote, urlparse
from zoneinfo import ZoneInfo

import requests
from icalendar import Calendar

from tp_scheduler.models import BusyBlock, Workout


class GoogleCalendarHook(Protocol):
    """Optional interface for fetching busy blocks via the Google Calendar API.

    To avoid storing OAuth tokens or client secrets in this repository, provide your own
    implementation that loads local credentials outside git and returns ``list[BusyBlock]``.
    """

    def fetch_busy_blocks(
        self,
        calendar_id: str,
        start_date: date,
        end_date: date,
        tz: ZoneInfo,
    ) -> list[BusyBlock]:
        ...


def fetch_ics_text(url_or_path: str, *, timeout: int = 20) -> str:
    """Fetch ICS content from an HTTP(S) URL, ``file://`` URI, or local filesystem path."""
    parsed = urlparse(url_or_path)
    if parsed.scheme in ("http", "https"):
        resp = requests.get(url_or_path, timeout=timeout)
        resp.raise_for_status()
        return resp.text
    if parsed.scheme == "file":
        return Path(unquote(parsed.path)).read_text(encoding="utf-8")
    local_path = Path(url_or_path)
    if local_path.is_file():
        return local_path.read_text(encoding="utf-8")
    raise ValueError(f"Unsupported ICS location or missing file: {url_or_path}")


def _to_local_datetime(
    raw_value: date | datetime,
    tz: ZoneInfo,
) -> tuple[datetime, bool]:
    """Convert an iCalendar DTSTART/DTEND value to a timezone-aware local datetime.

    Returns ``(local_datetime, is_all_day)``.
    """
    if isinstance(raw_value, datetime):
        if raw_value.tzinfo is None:
            return raw_value.replace(tzinfo=tz), False
        return raw_value.astimezone(tz), False
    # Plain date -> all-day event starting at local midnight
    return datetime.combine(raw_value, time(0, 0), tzinfo=tz), True


def _extract_event_bounds(
    component: object,
    tz: ZoneInfo,
) -> tuple[datetime, datetime, bool] | None:
    """Extract (start, end, is_all_day) from a VEVENT component, or None if invalid."""
    dtstart_prop = component.get("DTSTART")  # type: ignore[attr-defined]
    if dtstart_prop is None:
        return None
    start_dt, is_all_day = _to_local_datetime(dtstart_prop.dt, tz)

    dtend_prop = component.get("DTEND")  # type: ignore[attr-defined]
    duration_prop = component.get("DURATION")  # type: ignore[attr-defined]

    if dtend_prop is not None:
        end_dt, _ = _to_local_datetime(dtend_prop.dt, tz)
    elif duration_prop is not None:
        if is_all_day:
            end_dt = start_dt + duration_prop.dt
        else:
            # Perform elapsed-time addition in UTC so DST transitions preserve true duration.
            end_dt = (start_dt.astimezone(UTC) + duration_prop.dt).astimezone(tz)
    elif is_all_day:
        end_dt = start_dt + timedelta(days=1)
    else:
        # Default fallback for timed events without DTEND/DURATION
        end_dt = (start_dt.astimezone(UTC) + timedelta(hours=1)).astimezone(tz)

    if end_dt <= start_dt:
        return None
    return start_dt, end_dt, is_all_day


def _in_date_window(
    start_dt: datetime,
    end_dt: datetime,
    start_date: date | None,
    end_date: date | None,
) -> bool:
    """Return True if half-open interval [start_dt, end_dt) overlaps [start_date, end_date]."""
    effective_end_date = (end_dt - timedelta(microseconds=1)).date()
    if start_date is not None and effective_end_date < start_date:
        return False
    if end_date is not None and start_dt.date() > end_date:
        return False
    return True


def parse_tp_workouts(
    ics_text: str,
    tz_name: str = "America/Chicago",
    *,
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[Workout]:
    """Parse timed TrainingPeaks workouts from an ICS export feed.

    All-day notes/events without a scheduled start time are skipped because FuelIn
    anchor timing requires a concrete start time.
    """
    tz = ZoneInfo(tz_name)
    cal = Calendar.from_ical(ics_text)
    workouts: list[Workout] = []

    for component in cal.walk("VEVENT"):
        status = str(component.get("STATUS", "")).upper()
        if status == "CANCELLED":
            continue

        bounds = _extract_event_bounds(component, tz)
        if bounds is None:
            continue
        start_dt, end_dt, is_all_day = bounds
        if is_all_day:
            continue
        if not _in_date_window(start_dt, end_dt, start_date, end_date):
            continue

        uid = str(component.get("UID", f"tp-{start_dt.isoformat()}"))
        title = str(component.get("SUMMARY", "Untitled Workout")).strip()
        description = str(component.get("DESCRIPTION", "")).strip()
        workouts.append(
            Workout(
                uid=uid,
                title=title,
                start=start_dt,
                end=end_dt,
                description=description,
            )
        )

    workouts.sort(key=lambda w: (w.start, w.title))
    return workouts


def parse_busy_blocks(
    ics_text: str,
    source_name: str,
    tz_name: str = "America/Chicago",
    *,
    start_date: date | None = None,
    end_date: date | None = None,
    skip_all_day: bool = True,
) -> list[BusyBlock]:
    """Parse busy calendar events from a Google Calendar (or standard iCal) ICS feed.

    Cancelled events and ``TRANSP:TRANSPARENT`` (free) events are ignored.
    """
    tz = ZoneInfo(tz_name)
    cal = Calendar.from_ical(ics_text)
    blocks: list[BusyBlock] = []

    for component in cal.walk("VEVENT"):
        status = str(component.get("STATUS", "")).upper()
        if status == "CANCELLED":
            continue
        transp = str(component.get("TRANSP", "OPAQUE")).upper()
        if transp == "TRANSPARENT":
            continue

        bounds = _extract_event_bounds(component, tz)
        if bounds is None:
            continue
        start_dt, end_dt, is_all_day = bounds
        if is_all_day and skip_all_day:
            continue
        if not _in_date_window(start_dt, end_dt, start_date, end_date):
            continue

        title = str(component.get("SUMMARY", "Busy")).strip()
        blocks.append(
            BusyBlock(
                source=source_name,
                title=title,
                start=start_dt,
                end=end_dt,
                is_all_day=is_all_day,
            )
        )

    blocks.sort(key=lambda b: (b.start, b.end, b.source))
    return blocks
