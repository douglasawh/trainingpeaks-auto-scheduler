"""YAML configuration loader with environment variable expansion."""

from __future__ import annotations

import os
import re
from datetime import time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from tp_scheduler.models import (
    AppConfig,
    CalendarSource,
    PlaywrightConfig,
    SchedulingConfig,
    TimeWindow,
    TrainingPeaksConfig,
)

_ENV_VAR_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")


class ConfigError(ValueError):
    """Raised when configuration is missing required fields or invalid."""


def _expand_env_vars(value: Any, *, allow_missing: bool = False) -> Any:
    """Recursively expand ${VAR_NAME} placeholders using os.environ."""
    if isinstance(value, str):
        def _replace(match: re.Match[str]) -> str:
            var_name = match.group(1)
            if var_name not in os.environ:
                if allow_missing:
                    return match.group(0)
                raise ConfigError(
                    f"Environment variable '{var_name}' referenced in config is not set."
                )
            return os.environ[var_name]

        return _ENV_VAR_PATTERN.sub(_replace, value)
    if isinstance(value, list):
        return [_expand_env_vars(item, allow_missing=allow_missing) for item in value]
    if isinstance(value, dict):
        return {k: _expand_env_vars(v, allow_missing=allow_missing) for k, v in value.items()}
    return value


def _parse_hhmm(raw: str, label: str) -> time:
    try:
        parts = str(raw).strip().split(":")
        if len(parts) != 2:
            raise ValueError("Expected HH:MM")
        return time(hour=int(parts[0]), minute=int(parts[1]))
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"Invalid time '{raw}' in window '{label}'; expected HH:MM.") from exc


def _parse_windows(raw_list: list[dict[str, Any]] | None) -> tuple[TimeWindow, ...]:
    windows: list[TimeWindow] = []
    for entry in raw_list or []:
        label = str(entry.get("label", "window"))
        start = _parse_hhmm(entry["start"], label)
        end = _parse_hhmm(entry["end"], label)
        windows.append(TimeWindow(label=label, start=start, end=end))
    return tuple(windows)


def load_config(path: str | Path, *, allow_missing_env: bool = False) -> AppConfig:
    """Load and validate an AppConfig from a YAML file."""
    cfg_path = Path(path)
    if not cfg_path.is_file():
        raise ConfigError(f"Config file not found: {cfg_path}")

    raw_text = cfg_path.read_text(encoding="utf-8")
    raw_data = yaml.safe_load(raw_text) or {}
    if not isinstance(raw_data, dict):
        raise ConfigError("Top-level config must be a YAML mapping.")

    data = _expand_env_vars(raw_data, allow_missing=allow_missing_env)

    tz_name = str(data.get("timezone", "America/Chicago"))
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError as exc:
        raise ConfigError(f"Invalid timezone '{tz_name}' in config.") from exc

    tp_raw = data.get("trainingpeaks") or {}
    if not tp_raw.get("ics_url"):
        raise ConfigError("trainingpeaks.ics_url is required.")
    tp_cfg = TrainingPeaksConfig(
        ics_url=str(tp_raw["ics_url"]),
        calendar_url=str(tp_raw.get("calendar_url", "https://app.trainingpeaks.com/#calendar")),
        storage_state_path=str(tp_raw.get("storage_state_path", "storage_state.json")),
    )

    calendars: list[CalendarSource] = []
    for cal in data.get("calendars") or []:
        cal_type = cal.get("type", "ics")
        if cal_type not in ("ics", "google_api"):
            raise ConfigError(f"Unsupported calendar type '{cal_type}'.")
        calendars.append(
            CalendarSource(
                name=str(cal.get("name", "calendar")),
                type=cal_type,
                ics_url=str(cal.get("ics_url", "")),
                calendar_id=str(cal.get("calendar_id", "")),
            )
        )

    sched_raw = data.get("scheduling") or {}
    sched_cfg = SchedulingConfig(
        buffer_minutes=int(sched_raw.get("buffer_minutes", 15)),
        lookahead_days=int(sched_raw.get("lookahead_days", 7)),
        slot_step_minutes=int(sched_raw.get("slot_step_minutes", 15)),
        earliest_hour=int(sched_raw.get("earliest_hour", 5)),
        latest_hour=int(sched_raw.get("latest_hour", 21)),
        skip_all_day_busy=bool(sched_raw.get("skip_all_day_busy", True)),
        preferred_windows=_parse_windows(sched_raw.get("preferred_windows")),
        blackout_windows=_parse_windows(sched_raw.get("blackout_windows")),
    )

    pw_raw = data.get("playwright") or {}
    pw_cfg = PlaywrightConfig(
        headless=bool(pw_raw.get("headless", True)),
        timeout_ms=int(pw_raw.get("timeout_ms", 15000)),
        debug_dir=str(pw_raw.get("debug_dir", "debug_screenshots")),
        post_save_delay_ms=int(pw_raw.get("post_save_delay_ms", 1200)),
    )

    return AppConfig(
        timezone=tz_name,
        trainingpeaks=tp_cfg,
        calendars=tuple(calendars),
        scheduling=sched_cfg,
        playwright=pw_cfg,
    )
