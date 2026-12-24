"""Unit tests for the tp-scheduler CLI."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from tp_scheduler.cli import main

TP_ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:tp-1
SUMMARY:Tempo Bike
DTSTART;TZID=America/Chicago:20261224T090000
DTEND;TZID=America/Chicago:20261224T100000
END:VEVENT
END:VCALENDAR
"""

GCAL_ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:gc-1
SUMMARY:Sprint Planning
DTSTART;TZID=America/Chicago:20261224T090000
DTEND;TZID=America/Chicago:20261224T100000
END:VEVENT
END:VCALENDAR
"""


class FakeClient:
    applied_batches: list[int] = []

    def __init__(self, tp_config: Any, pw_config: Any) -> None:
        self.tp_config = tp_config
        self.pw_config = pw_config

    def apply_changes(self, changes: list[Any]) -> int:
        count = sum(1 for c in changes if c.status == "move")
        self.applied_batches.append(count)
        return count


def test_cli_check_config(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = main(["check-config", "--config", "config.example.yaml"])
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "Config OK:" in out
    assert "America/Chicago" in out


def test_cli_sync_defaults_to_dry_run_without_mutating(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tp_file = tmp_path / "tp.ics"
    gc_file = tmp_path / "gc.ics"
    tp_file.write_text(TP_ICS, encoding="utf-8")
    gc_file.write_text(GCAL_ICS, encoding="utf-8")
    FakeClient.applied_batches.clear()

    exit_code = main(
        [
            "sync",
            "--config",
            "config.example.yaml",
            "--tp-ics",
            str(tp_file),
            "--gcal-ics",
            str(gc_file),
            "--start-date",
            "2026-12-24",
        ],
        client_factory=FakeClient,  # type: ignore[arg-type]
    )
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "DRY RUN" in out
    assert "[MOVE]" in out
    assert "Tempo Bike" in out
    assert FakeClient.applied_batches == []


def test_cli_sync_apply_invokes_client(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tp_file = tmp_path / "tp.ics"
    gc_file = tmp_path / "gc.ics"
    tp_file.write_text(TP_ICS, encoding="utf-8")
    gc_file.write_text(GCAL_ICS, encoding="utf-8")
    FakeClient.applied_batches.clear()

    exit_code = main(
        [
            "sync",
            "--config",
            "config.example.yaml",
            "--tp-ics",
            str(tp_file),
            "--gcal-ics",
            str(gc_file),
            "--start-date",
            "2026-12-24",
            "--apply",
        ],
        client_factory=FakeClient,  # type: ignore[arg-type]
    )
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "APPLY" in out
    assert "Applied 1 workout start-time update(s)" in out
    assert FakeClient.applied_batches == [1]
