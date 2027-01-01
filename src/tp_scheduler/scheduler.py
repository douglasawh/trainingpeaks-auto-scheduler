"""Pure-Python conflict detection and optimal replacement slot placement engine."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from tp_scheduler.models import BusyBlock, ScheduledChange, SchedulingConfig, TimeWindow, Workout


def merge_busy_blocks(blocks: list[BusyBlock]) -> list[tuple[datetime, datetime]]:
    """Merge overlapping or adjacent busy intervals into sorted disjoint (start, end) pairs."""
    if not blocks:
        return []
    sorted_intervals = sorted((b.start, b.end) for b in blocks)
    merged: list[tuple[datetime, datetime]] = [sorted_intervals[0]]
    for start, end in sorted_intervals[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def overlaps_with_buffer(
    start: datetime,
    end: datetime,
    busy_start: datetime,
    busy_end: datetime,
    buffer_minutes: int,
) -> bool:
    """Return True if [start, end) overlaps [busy_start - buffer, busy_end + buffer).

    Converts aware datetimes to UTC before applying the buffer so DST transitions
    always enforce exact elapsed minutes.
    """
    buf = timedelta(minutes=buffer_minutes)
    if start.tzinfo is not None and end.tzinfo is not None:
        s_utc = start.astimezone(UTC)
        e_utc = end.astimezone(UTC)
    else:
        s_utc, e_utc = start, end

    if busy_start.tzinfo is not None and busy_end.tzinfo is not None:
        bs_utc = busy_start.astimezone(UTC)
        be_utc = busy_end.astimezone(UTC)
    else:
        bs_utc, be_utc = busy_start, busy_end

    return s_utc < (be_utc + buf) and e_utc > (bs_utc - buf)


def find_conflicting_blocks(
    workout: Workout,
    busy_blocks: list[BusyBlock],
    buffer_minutes: int,
) -> list[BusyBlock]:
    """Return all busy blocks overlapping a workout (including buffer)."""
    return [
        b
        for b in busy_blocks
        if overlaps_with_buffer(workout.start, workout.end, b.start, b.end, buffer_minutes)
    ]


def generate_candidate_slots(
    day: date,
    duration: timedelta,
    config: SchedulingConfig,
    tz: ZoneInfo,
) -> list[tuple[datetime, datetime]]:
    """Generate candidate [start, end] slots on ``day`` respecting hours and blackout windows.

    Stepping and duration addition occur in UTC so DST spring-forward gaps never produce
    nonexistent wall times and fall-back transitions preserve true elapsed workout duration.
    """
    if config.latest_hour == 24:
        day_end_local = datetime.combine(day + timedelta(days=1), datetime.min.time(), tzinfo=tz)
    else:
        day_end_local = datetime(day.year, day.month, day.day, config.latest_hour, 0, tzinfo=tz)

    day_start_local = datetime(day.year, day.month, day.day, config.earliest_hour, 0, tzinfo=tz)
    cursor_utc = day_start_local.astimezone(UTC)
    day_end_utc = day_end_local.astimezone(UTC)
    step = timedelta(minutes=config.slot_step_minutes)
    candidates: list[tuple[datetime, datetime]] = []

    while cursor_utc + duration <= day_end_utc:
        slot_start = cursor_utc.astimezone(tz)
        slot_end = (cursor_utc + duration).astimezone(tz)
        if not any(bw.overlaps_interval(slot_start, slot_end) for bw in config.blackout_windows):
            candidates.append((slot_start, slot_end))
        cursor_utc += step

    return candidates


def _slot_score(
    slot_start: datetime,
    slot_end: datetime,
    original_start: datetime,
    preferred_windows: tuple[TimeWindow, ...],
) -> tuple[int, float, datetime]:
    """Lower tuple is better: preferred window index first, then minimal shift distance."""
    pref_rank = len(preferred_windows)
    for idx, win in enumerate(preferred_windows):
        if win.contains_interval(slot_start, slot_end):
            pref_rank = idx
            break
    distance_minutes = abs((slot_start - original_start).total_seconds()) / 60.0
    return (pref_rank, distance_minutes, slot_start)


def plan_reschedules(
    workouts: list[Workout],
    busy_blocks: list[BusyBlock],
    config: SchedulingConfig,
    *,
    tz_name: str = "America/Chicago",
) -> list[ScheduledChange]:
    """Detect conflicting workouts and compute optimal same-day replacement start times.

    Non-conflicting workouts stay in place and act as occupied blocks so rescheduled
    workouts never collide with them or with each other.
    """
    tz = ZoneInfo(tz_name)
    sorted_workouts = sorted(workouts, key=lambda w: (w.start, w.title))

    conflicting: list[tuple[Workout, list[BusyBlock]]] = []
    occupied_blocks: list[BusyBlock] = list(busy_blocks)

    for workout in sorted_workouts:
        hits = find_conflicting_blocks(workout, busy_blocks, config.buffer_minutes)
        if hits:
            conflicting.append((workout, hits))
        else:
            # Keep non-conflicting workouts anchored so nothing moves on top of them.
            occupied_blocks.append(
                BusyBlock(
                    source="workout-fixed",
                    title=workout.title,
                    start=workout.start,
                    end=workout.end,
                )
            )

    changes: list[ScheduledChange] = []
    for workout, hits in conflicting:
        duration_utc = workout.end.astimezone(UTC) - workout.start.astimezone(UTC)
        candidates = generate_candidate_slots(
            workout.start.astimezone(tz).date(),
            duration_utc,
            config,
            tz,
        )
        merged_occupied = merge_busy_blocks(occupied_blocks)
        valid_slots = [
            (s, e)
            for s, e in candidates
            if not any(
                overlaps_with_buffer(s, e, occ_s, occ_e, config.buffer_minutes)
                for occ_s, occ_e in merged_occupied
            )
        ]

        if not valid_slots:
            changes.append(
                ScheduledChange(
                    workout=workout,
                    conflicts=tuple(hits),
                    proposed_start=None,
                    proposed_end=None,
                    status="unplaceable",
                    reason="No open same-day slot fits within configured hours, buffer, and blackout windows.",
                )
            )
            continue

        best_start, best_end = min(
            valid_slots,
            key=lambda pair: _slot_score(
                pair[0], pair[1], workout.start, config.preferred_windows
            ),
        )
        occupied_blocks.append(
            BusyBlock(
                source="workout-moved",
                title=workout.title,
                start=best_start,
                end=best_end,
            )
        )
        changes.append(
            ScheduledChange(
                workout=workout,
                conflicts=tuple(hits),
                proposed_start=best_start,
                proposed_end=best_end,
                status="move",
            )
        )

    return changes
