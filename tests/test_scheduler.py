"""Unit tests for the pure-Python conflict detection and slot placement engine."""

from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

from tp_scheduler.models import BusyBlock, SchedulingConfig, TimeWindow, Workout
from tp_scheduler.scheduler import (
    merge_busy_blocks,
    overlaps_with_buffer,
    plan_reschedules,
)

TZ = ZoneInfo("America/Chicago")


def _dt(hour: int, minute: int = 0, day: int = 24) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=TZ)


def test_merge_busy_blocks_combines_overlapping_and_adjacent() -> None:
    blocks = [
        BusyBlock("primary", "A", _dt(9, 0), _dt(10, 0)),
        BusyBlock("on-call", "B", _dt(9, 30), _dt(11, 0)),
        BusyBlock("travel", "C", _dt(11, 0), _dt(12, 0)),
        BusyBlock("primary", "D", _dt(14, 0), _dt(15, 0)),
    ]
    merged = merge_busy_blocks(blocks)
    assert merged == [(_dt(9, 0), _dt(12, 0)), (_dt(14, 0), _dt(15, 0))]


def test_overlaps_with_buffer_boundary() -> None:
    # Exact boundary with 0 buffer does not overlap
    assert not overlaps_with_buffer(_dt(7, 0), _dt(8, 0), _dt(8, 0), _dt(9, 0), buffer_minutes=0)
    # With 15m buffer, it does overlap
    assert overlaps_with_buffer(_dt(7, 0), _dt(8, 0), _dt(8, 0), _dt(9, 0), buffer_minutes=15)
    # Exactly 15m gap with 15m buffer is clear
    assert not overlaps_with_buffer(_dt(6, 45), _dt(7, 45), _dt(8, 0), _dt(9, 0), buffer_minutes=15)


def test_plan_reschedules_moves_to_preferred_window_first() -> None:
    workout = Workout("w1", "Z2 Ride", _dt(10, 0), _dt(11, 0))
    busy = [BusyBlock("primary", "Design Review", _dt(10, 0), _dt(11, 0))]
    cfg = SchedulingConfig(
        buffer_minutes=15,
        earliest_hour=5,
        latest_hour=21,
        slot_step_minutes=15,
        preferred_windows=(
            TimeWindow("morning", time(6, 0), time(9, 0)),
            TimeWindow("evening", time(17, 0), time(20, 0)),
        ),
    )
    changes = plan_reschedules([workout], busy, cfg)
    assert len(changes) == 1
    ch = changes[0]
    assert ch.status == "move"
    assert ch.proposed_start == _dt(8, 0)  # closest slot inside preferred morning window
    assert ch.proposed_end == _dt(9, 0)


def test_plan_reschedules_respects_blackout_windows() -> None:
    workout = Workout("w1", "Easy Run", _dt(12, 0), _dt(12, 45))
    busy = [BusyBlock("primary", "Sync", _dt(12, 0), _dt(12, 30))]
    cfg = SchedulingConfig(
        buffer_minutes=15,
        earliest_hour=11,
        latest_hour=15,
        slot_step_minutes=15,
        blackout_windows=(TimeWindow("lunch", time(12, 0), time(13, 0)),),
    )
    changes = plan_reschedules([workout], busy, cfg)
    assert len(changes) == 1
    assert changes[0].status == "move"
    assert changes[0].proposed_start == _dt(11, 0)
    assert changes[0].proposed_end == _dt(11, 45)


def test_plan_reschedules_avoids_colliding_with_fixed_and_other_moved_workouts() -> None:
    fixed = Workout("w-fixed", "Morning Lift", _dt(6, 0), _dt(7, 0))
    conflict1 = Workout("w1", "Ride A", _dt(9, 0), _dt(10, 0))
    conflict2 = Workout("w2", "Run B", _dt(9, 30), _dt(10, 30))
    busy = [BusyBlock("primary", "All Hands", _dt(9, 0), _dt(11, 0))]
    cfg = SchedulingConfig(
        buffer_minutes=15,
        earliest_hour=6,
        latest_hour=15,
        slot_step_minutes=15,
    )
    changes = plan_reschedules([fixed, conflict1, conflict2], busy, cfg)
    assert len(changes) == 2
    assert all(c.status == "move" for c in changes)
    s1, e1 = changes[0].proposed_start, changes[0].proposed_end
    s2, e2 = changes[1].proposed_start, changes[1].proposed_end
    assert s1 is not None and e1 is not None and s2 is not None and e2 is not None
    # Ensure moved workouts do not overlap each other or the fixed lift (with 15m buffer)
    assert not overlaps_with_buffer(s1, e1, s2, e2, 15)
    assert not overlaps_with_buffer(s1, e1, fixed.start, fixed.end, 15)
    assert not overlaps_with_buffer(s2, e2, fixed.start, fixed.end, 15)


def test_plan_reschedules_marks_unplaceable_when_day_full() -> None:
    workout = Workout("w1", "Long Ride", _dt(9, 0), _dt(11, 0))
    busy = [BusyBlock("on-call", "Incident Bridge", _dt(5, 0), _dt(21, 0))]
    cfg = SchedulingConfig(buffer_minutes=15, earliest_hour=5, latest_hour=21)
    changes = plan_reschedules([workout], busy, cfg)
    assert len(changes) == 1
    assert changes[0].status == "unplaceable"
    assert changes[0].proposed_start is None
    assert changes[0].shift_minutes is None


def test_plan_reschedules_returns_empty_when_no_conflicts() -> None:
    workout = Workout("w1", "Early Ride", _dt(6, 0), _dt(7, 0))
    busy = [BusyBlock("primary", "Standup", _dt(9, 0), _dt(9, 30))]
    cfg = SchedulingConfig(buffer_minutes=15)
    assert plan_reschedules([workout], busy, cfg) == []


def test_overlaps_with_buffer_across_utc_and_chicago() -> None:
    from datetime import UTC

    # 2026-12-24 09:00–10:00 CST == 15:00–16:00 UTC
    w_start_utc = datetime(2026, 12, 24, 15, 0, tzinfo=UTC)
    w_end_utc = datetime(2026, 12, 24, 16, 0, tzinfo=UTC)
    b_start_chi = _dt(10, 10)  # 10m gap -> conflicts with 15m buffer
    b_end_chi = _dt(11, 0)
    assert overlaps_with_buffer(w_start_utc, w_end_utc, b_start_chi, b_end_chi, buffer_minutes=15)
    assert not overlaps_with_buffer(w_start_utc, w_end_utc, b_start_chi, b_end_chi, buffer_minutes=10)


def test_overlaps_with_buffer_exact_across_dst_spring_forward() -> None:
    from datetime import UTC

    # 2026-03-08 02:00 CST -> 03:00 CDT.
    # 01:45 CST == 07:45 UTC; 03:00 CDT == 08:00 UTC (exact 15-minute real gap).
    w_start = datetime(2026, 3, 8, 1, 0, tzinfo=TZ)
    w_end = datetime(2026, 3, 8, 1, 45, tzinfo=TZ)
    b_start = datetime(2026, 3, 8, 8, 0, tzinfo=UTC).astimezone(TZ)
    b_end = datetime(2026, 3, 8, 8, 30, tzinfo=UTC).astimezone(TZ)
    assert not overlaps_with_buffer(w_start, w_end, b_start, b_end, buffer_minutes=15)
    assert overlaps_with_buffer(w_start, w_end, b_start, b_end, buffer_minutes=16)


def test_generate_candidate_slots_dst_spring_forward_has_real_durations() -> None:
    from datetime import UTC, date, timedelta

    from tp_scheduler.scheduler import generate_candidate_slots

    cfg = SchedulingConfig(earliest_hour=1, latest_hour=5, slot_step_minutes=30)
    slots = generate_candidate_slots(date(2026, 3, 8), timedelta(minutes=60), cfg, TZ)
    assert slots
    for start, end in slots:
        elapsed = end.astimezone(UTC) - start.astimezone(UTC)
        assert elapsed == timedelta(minutes=60)
        # Ensure round-tripping through UTC keeps the same wall-clock time (no gap times).
        assert start.astimezone(UTC).astimezone(TZ).hour == start.hour
        assert end.astimezone(UTC).astimezone(TZ).hour == end.hour


def test_plan_reschedules_utc_workout_against_chicago_busy_block() -> None:
    from datetime import UTC

    # 15:00–16:00 UTC on 2026-12-24 == 09:00–10:00 CST in America/Chicago
    workout = Workout(
        "w-utc",
        "Sweet Spot",
        datetime(2026, 12, 24, 15, 0, tzinfo=UTC),
        datetime(2026, 12, 24, 16, 0, tzinfo=UTC),
    )
    busy = [BusyBlock("primary", "Standup", _dt(9, 15), _dt(9, 45))]
    cfg = SchedulingConfig(buffer_minutes=15, earliest_hour=6, latest_hour=15)
    changes = plan_reschedules([workout], busy, cfg, tz_name="America/Chicago")
    assert len(changes) == 1
    assert changes[0].status == "move"
    assert changes[0].proposed_start is not None
    assert changes[0].proposed_start.tzinfo == TZ
    assert not overlaps_with_buffer(
        changes[0].proposed_start,
        changes[0].proposed_end,  # type: ignore[arg-type]
        busy[0].start,
        busy[0].end,
        buffer_minutes=15,
    )
