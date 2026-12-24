"""Core data models for TrainingPeaks workouts, calendar busy blocks, and configuration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import Literal


@dataclass(frozen=True)
class TimeWindow:
    """A daily recurring local time window (e.g., 06:00–09:00)."""

    label: str
    start: time
    end: time

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise ValueError(f"TimeWindow '{self.label}' end ({self.end}) must be after start ({self.start})")

    def contains_interval(self, start_dt: datetime, end_dt: datetime) -> bool:
        """Return True if [start_dt, end_dt] fits completely within this window on its start day."""
        win_start = start_dt.replace(
            hour=self.start.hour, minute=self.start.minute, second=0, microsecond=0
        )
        win_end = start_dt.replace(
            hour=self.end.hour, minute=self.end.minute, second=0, microsecond=0
        )
        return start_dt >= win_start and end_dt <= win_end

    def overlaps_interval(self, start_dt: datetime, end_dt: datetime) -> bool:
        """Return True if [start_dt, end_dt) overlaps this window on its start day."""
        win_start = start_dt.replace(
            hour=self.start.hour, minute=self.start.minute, second=0, microsecond=0
        )
        win_end = start_dt.replace(
            hour=self.end.hour, minute=self.end.minute, second=0, microsecond=0
        )
        return start_dt < win_end and end_dt > win_start


@dataclass(frozen=True)
class Workout:
    """A planned TrainingPeaks workout parsed from an ICS feed or structured input."""

    uid: str
    title: str
    start: datetime
    end: datetime
    description: str = ""

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise ValueError(f"Workout '{self.title}' end ({self.end}) must be after start ({self.start})")

    @property
    def duration(self) -> timedelta:
        return self.end - self.start


@dataclass(frozen=True)
class BusyBlock:
    """A busy time block parsed from a calendar feed."""

    source: str
    title: str
    start: datetime
    end: datetime
    is_all_day: bool = False

    def __post_init__(self) -> None:
        if self.end <= self.start:
            raise ValueError(f"BusyBlock '{self.title}' end ({self.end}) must be after start ({self.start})")


@dataclass(frozen=True)
class ScheduledChange:
    """Proposed or applied shift for a single conflicting workout."""

    workout: Workout
    conflicts: tuple[BusyBlock, ...]
    proposed_start: datetime | None
    proposed_end: datetime | None
    status: Literal["move", "unplaceable"]
    reason: str = ""

    @property
    def shift_minutes(self) -> int | None:
        if self.proposed_start is None:
            return None
        return int(round((self.proposed_start - self.workout.start).total_seconds() / 60))


@dataclass(frozen=True)
class CalendarSource:
    """Configuration for a busy calendar source."""

    name: str
    type: Literal["ics", "google_api"] = "ics"
    ics_url: str = ""
    calendar_id: str = ""


@dataclass(frozen=True)
class SchedulingConfig:
    """Rules controlling overlap detection and replacement slot placement."""

    buffer_minutes: int = 15
    lookahead_days: int = 7
    slot_step_minutes: int = 15
    earliest_hour: int = 5
    latest_hour: int = 21
    skip_all_day_busy: bool = True
    preferred_windows: tuple[TimeWindow, ...] = ()
    blackout_windows: tuple[TimeWindow, ...] = ()

    def __post_init__(self) -> None:
        if self.buffer_minutes < 0:
            raise ValueError("buffer_minutes must be >= 0")
        if self.lookahead_days < 1:
            raise ValueError("lookahead_days must be >= 1")
        if self.slot_step_minutes < 1:
            raise ValueError("slot_step_minutes must be >= 1")
        if not (0 <= self.earliest_hour < self.latest_hour <= 24):
            raise ValueError("earliest_hour and latest_hour must satisfy 0 <= earliest < latest <= 24")


@dataclass(frozen=True)
class PlaywrightConfig:
    """Configuration for Playwright browser automation."""

    headless: bool = True
    timeout_ms: int = 15000
    debug_dir: str = "debug_screenshots"
    post_save_delay_ms: int = 1200


@dataclass(frozen=True)
class TrainingPeaksConfig:
    """Configuration for TrainingPeaks ICS export and web UI."""

    ics_url: str
    calendar_url: str = "https://app.trainingpeaks.com/#calendar"
    storage_state_path: str = "storage_state.json"


@dataclass(frozen=True)
class AppConfig:
    """Top-level application configuration."""

    timezone: str
    trainingpeaks: TrainingPeaksConfig
    calendars: tuple[CalendarSource, ...] = field(default_factory=tuple)
    scheduling: SchedulingConfig = field(default_factory=SchedulingConfig)
    playwright: PlaywrightConfig = field(default_factory=PlaywrightConfig)
