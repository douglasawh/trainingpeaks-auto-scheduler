"""Unit tests for TrainingPeaks and Google Calendar ICS parsing."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from tp_scheduler.ics_parser import fetch_ics_text, parse_busy_blocks, parse_tp_workouts

SAMPLE_TP_ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//TrainingPeaks//Calendar//EN
BEGIN:VEVENT
UID:tp-workout-1
SUMMARY:Z2 Endurance Ride
DESCRIPTION:90 min aerobic base
DTSTART:20261224T130000Z
DTEND:20261224T143000Z
END:VEVENT
BEGIN:VEVENT
UID:tp-workout-2
SUMMARY:Threshold Run
DTSTART;TZID=America/Chicago:20261224T170000
DURATION:PT45M
END:VEVENT
BEGIN:VEVENT
UID:tp-all-day
SUMMARY:Rest Day Note
DTSTART;VALUE=DATE:20261224
DTEND;VALUE=DATE:20261225
END:VEVENT
BEGIN:VEVENT
UID:tp-cancelled
STATUS:CANCELLED
SUMMARY:Cancelled Swim
DTSTART:20261224T150000Z
DTEND:20261224T160000Z
END:VEVENT
END:VCALENDAR
"""

SAMPLE_GCAL_ICS = """BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//Google Inc//Google Calendar 70.9054//EN
BEGIN:VEVENT
UID:gcal-1
SUMMARY:Standup
DTSTART:20261224T140000Z
DTEND:20261224T143000Z
TRANSP:OPAQUE
END:VEVENT
BEGIN:VEVENT
UID:gcal-free
SUMMARY:Reminder (Free)
DTSTART:20261224T150000Z
DTEND:20261224T160000Z
TRANSP:TRANSPARENT
END:VEVENT
BEGIN:VEVENT
UID:gcal-allday
SUMMARY:Company Holiday
DTSTART;VALUE=DATE:20261224
DTEND;VALUE=DATE:20261225
END:VEVENT
BEGIN:VEVENT
UID:gcal-cancelled
SUMMARY:Old Meeting
STATUS:CANCELLED
DTSTART:20261224T180000Z
DTEND:20261224T190000Z
END:VEVENT
END:VCALENDAR
"""


def test_parse_tp_workouts_converts_utc_to_chicago_and_handles_duration() -> None:
    # 2026-12-24 is CST (UTC-6)
    workouts = parse_tp_workouts(
        SAMPLE_TP_ICS,
        "America/Chicago",
        start_date=date(2026, 12, 24),
        end_date=date(2026, 12, 24),
    )
    assert len(workouts) == 2
    ride, run = workouts
    assert ride.title == "Z2 Endurance Ride"
    assert ride.start.hour == 7 and ride.start.minute == 0
    assert ride.end.hour == 8 and ride.end.minute == 30
    assert run.title == "Threshold Run"
    assert run.start.hour == 17 and run.start.minute == 0
    assert run.end.hour == 17 and run.end.minute == 45


def test_parse_tp_workouts_dst_summer_cdt() -> None:
    # 2026-07-15 is CDT (UTC-5)
    summer_ics = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:tp-summer
SUMMARY:Summer Tempo Ride
DTSTART:20260715T120000Z
DTEND:20260715T130000Z
END:VEVENT
END:VCALENDAR
"""
    workouts = parse_tp_workouts(summer_ics, "America/Chicago")
    assert len(workouts) == 1
    assert workouts[0].start.hour == 7
    assert workouts[0].end.hour == 8


def test_parse_busy_blocks_filters_transparent_cancelled_and_allday() -> None:
    blocks = parse_busy_blocks(
        SAMPLE_GCAL_ICS,
        "primary",
        "America/Chicago",
        start_date=date(2026, 12, 24),
        end_date=date(2026, 12, 24),
        skip_all_day=True,
    )
    assert len(blocks) == 1
    assert blocks[0].title == "Standup"
    assert blocks[0].source == "primary"
    assert blocks[0].start.hour == 8 and blocks[0].start.minute == 0
    assert blocks[0].end.hour == 8 and blocks[0].end.minute == 30


def test_parse_busy_blocks_can_include_all_day() -> None:
    blocks = parse_busy_blocks(
        SAMPLE_GCAL_ICS,
        "travel",
        "America/Chicago",
        skip_all_day=False,
    )
    titles = {b.title for b in blocks}
    assert titles == {"Standup", "Company Holiday"}


def test_parse_tp_workouts_respects_date_filter() -> None:
    workouts = parse_tp_workouts(
        SAMPLE_TP_ICS,
        "America/Chicago",
        start_date=date(2026, 12, 25),
        end_date=date(2026, 12, 26),
    )
    assert workouts == []


def test_fetch_ics_text_local_file_and_uri(tmp_path: Path) -> None:
    ics_file = tmp_path / "sample.ics"
    ics_file.write_text(SAMPLE_TP_ICS, encoding="utf-8")
    assert "Z2 Endurance Ride" in fetch_ics_text(str(ics_file))
    assert "Z2 Endurance Ride" in fetch_ics_text(ics_file.as_uri())
