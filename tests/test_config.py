"""Unit tests for YAML config loading and env var expansion."""

from __future__ import annotations

from pathlib import Path

import pytest

from tp_scheduler.config import ConfigError, load_config


def test_load_config_example_with_allow_missing_env() -> None:
    cfg = load_config("config.example.yaml", allow_missing_env=True)
    assert cfg.timezone == "America/Chicago"
    assert cfg.scheduling.buffer_minutes == 15
    assert len(cfg.scheduling.preferred_windows) == 2
    assert len(cfg.scheduling.blackout_windows) == 1


def test_load_config_expands_env_vars(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_TP_URL", "file:///tmp/tp.ics")
    monkeypatch.setenv("TEST_GCAL_URL", "file:///tmp/gcal.ics")
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        """
timezone: "America/Chicago"
trainingpeaks:
  ics_url: "${TEST_TP_URL}"
calendars:
  - name: "primary"
    ics_url: "${TEST_GCAL_URL}"
    type: "ics"
""",
        encoding="utf-8",
    )
    cfg = load_config(cfg_file)
    assert cfg.trainingpeaks.ics_url == "file:///tmp/tp.ics"
    assert cfg.calendars[0].ics_url == "file:///tmp/gcal.ics"


def test_load_config_raises_on_missing_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MISSING_TP_URL", raising=False)
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        """
trainingpeaks:
  ics_url: "${MISSING_TP_URL}"
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="MISSING_TP_URL"):
        load_config(cfg_file)


def test_load_config_raises_on_invalid_timezone(tmp_path: Path) -> None:
    cfg_file = tmp_path / "config.yaml"
    cfg_file.write_text(
        """
timezone: "America/Not_A_Real_Zone"
trainingpeaks:
  ics_url: "file:///tmp/tp.ics"
""",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="Invalid timezone"):
        load_config(cfg_file)
