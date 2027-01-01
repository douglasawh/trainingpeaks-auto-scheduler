"""Unit tests for the mocked Playwright TrainingPeaks client."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from tp_scheduler.models import (
    BusyBlock,
    PlaywrightConfig,
    ScheduledChange,
    TrainingPeaksConfig,
    Workout,
)
from tp_scheduler.tp_client import (
    SelectorNotFoundError,
    SessionStateMissingError,
    TrainingPeaksClient,
)

TZ = ZoneInfo("America/Chicago")


class FakeLocator:
    def __init__(self, *, visible: bool = False, actions: list[str] | None = None, name: str = "") -> None:
        self._visible = visible
        self._actions = actions if actions is not None else []
        self._name = name
        self.children: dict[str, FakeLocator] = {}

    @property
    def first(self) -> FakeLocator:
        return self

    def count(self) -> int:
        return 1 if self._visible else 0

    def is_visible(self) -> bool:
        return self._visible

    def locator(self, selector: str) -> FakeLocator:
        return self.children.get(selector, FakeLocator(visible=False))

    def click(self, timeout: int = 0) -> None:
        self._actions.append(f"click:{self._name}")

    def fill(self, value: str, timeout: int = 0) -> None:
        self._actions.append(f"fill:{self._name}={value}")


class FakePage:
    def __init__(self, root_children: dict[str, FakeLocator], actions: list[str]) -> None:
        self._children = root_children
        self._actions = actions
        self.url = "https://app.trainingpeaks.com/#calendar"
        self.screenshots: list[str] = []

    def locator(self, selector: str) -> FakeLocator:
        return self._children.get(selector, FakeLocator(visible=False))

    def wait_for_timeout(self, ms: int) -> None:
        self._actions.append(f"wait:{ms}")

    def screenshot(self, path: str, full_page: bool = True) -> None:
        self.screenshots.append(path)
        Path(path).write_bytes(b"fake-png")


def _sample_change() -> ScheduledChange:
    w = Workout(
        "w1",
        "Tempo Ride",
        datetime(2026, 12, 24, 9, 0, tzinfo=TZ),
        datetime(2026, 12, 24, 10, 0, tzinfo=TZ),
    )
    b = BusyBlock(
        "primary",
        "Standup",
        datetime(2026, 12, 24, 9, 0, tzinfo=TZ),
        datetime(2026, 12, 24, 9, 30, tzinfo=TZ),
    )
    return ScheduledChange(
        workout=w,
        conflicts=(b,),
        proposed_start=datetime(2026, 12, 24, 7, 30, tzinfo=TZ),
        proposed_end=datetime(2026, 12, 24, 8, 30, tzinfo=TZ),
        status="move",
    )


def test_apply_changes_uses_fallback_selectors_and_updates_time(tmp_path: Path) -> None:
    actions: list[str] = []
    # Populate only fallback selectors (second entry in each list) to prove fallback resolution works.
    card = FakeLocator(visible=True, actions=actions, name="card")
    day_cell = FakeLocator(visible=True, actions=actions, name="day")
    day_cell.children['[data-cy="workout-card"]:has-text("Tempo Ride")'] = card

    time_input = FakeLocator(visible=True, actions=actions, name="time")
    save_btn = FakeLocator(visible=True, actions=actions, name="save")
    modal = FakeLocator(visible=True, actions=actions, name="modal")
    modal.children['input[name="startTime"]'] = time_input
    modal.children['button:has-text("Save & Close")'] = save_btn

    page = FakePage(
        {
            '[data-cy="day-2026-12-24"]': day_cell,
            ".workoutQuickView": modal,
        },
        actions,
    )
    client = TrainingPeaksClient(
        TrainingPeaksConfig(ics_url="file:///tmp/tp.ics"),
        PlaywrightConfig(debug_dir=str(tmp_path / "dbg"), post_save_delay_ms=100),
        page=page,
    )
    applied = client.apply_changes([_sample_change()])
    assert applied == 1
    assert actions == [
        "click:card",
        "fill:time=7:30 AM",
        "click:save",
        "wait:100",
    ]


def test_selector_failure_captures_debug_screenshot_and_json_log(tmp_path: Path) -> None:
    dbg_dir = tmp_path / "debug_screenshots"
    page = FakePage({}, [])
    client = TrainingPeaksClient(
        TrainingPeaksConfig(ics_url="file:///tmp/tp.ics"),
        PlaywrightConfig(debug_dir=str(dbg_dir)),
        page=page,
    )
    with pytest.raises(SelectorNotFoundError, match="day cell 2026-12-24"):
        client.apply_changes([_sample_change()])

    pngs = list(dbg_dir.glob("*.png"))
    logs = list(dbg_dir.glob("*.json"))
    assert len(pngs) == 1
    assert len(logs) == 1
    payload = json.loads(logs[0].read_text(encoding="utf-8"))
    assert "day cell 2026-12-24" in payload["error"]
    assert payload["url"] == "https://app.trainingpeaks.com/#calendar"


def test_missing_storage_state_raises_clear_error(tmp_path: Path) -> None:
    client = TrainingPeaksClient(
        TrainingPeaksConfig(
            ics_url="file:///tmp/tp.ics",
            storage_state_path=str(tmp_path / "nonexistent_state.json"),
        ),
        PlaywrightConfig(debug_dir=str(tmp_path / "dbg")),
    )
    with pytest.raises(SessionStateMissingError, match="tp-scheduler login"):
        client.apply_changes([_sample_change()])


def test_apply_changes_escapes_quotes_in_workout_title(tmp_path: Path) -> None:
    actions: list[str] = []
    title = 'Z2 "Base" Ride'
    escaped = 'Z2 \\"Base\\" Ride'
    card = FakeLocator(visible=True, actions=actions, name="card")
    day_cell = FakeLocator(visible=True, actions=actions, name="day")
    day_cell.children[f'.activityHeader:has-text("{escaped}")'] = card

    time_input = FakeLocator(visible=True, actions=actions, name="time")
    save_btn = FakeLocator(visible=True, actions=actions, name="save")
    modal = FakeLocator(visible=True, actions=actions, name="modal")
    modal.children['[data-cy="planned-start-time"]'] = time_input
    modal.children['[data-cy="save-and-close"]'] = save_btn

    page = FakePage(
        {
            '[data-date="2026-12-24"]': day_cell,
            '[data-cy="workout-quick-view"]': modal,
        },
        actions,
    )
    w = Workout(
        "w-quote",
        title,
        datetime(2026, 12, 24, 9, 0, tzinfo=TZ),
        datetime(2026, 12, 24, 10, 0, tzinfo=TZ),
    )
    b = BusyBlock(
        "primary",
        "Standup",
        datetime(2026, 12, 24, 9, 0, tzinfo=TZ),
        datetime(2026, 12, 24, 9, 30, tzinfo=TZ),
    )
    change = ScheduledChange(
        workout=w,
        conflicts=(b,),
        proposed_start=datetime(2026, 12, 24, 7, 0, tzinfo=TZ),
        proposed_end=datetime(2026, 12, 24, 8, 0, tzinfo=TZ),
        status="move",
    )
    client = TrainingPeaksClient(
        TrainingPeaksConfig(ics_url="file:///tmp/tp.ics"),
        PlaywrightConfig(debug_dir=str(tmp_path / "dbg"), post_save_delay_ms=50),
        page=page,
    )
    assert client.apply_changes([change]) == 1
    assert "fill:time=7:00 AM" in actions
