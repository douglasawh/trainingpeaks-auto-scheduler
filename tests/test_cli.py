"""Unit tests for the tp-scheduler CLI."""

from __future__ import annotations

import json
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


def test_cli_export_events_writes_json_with_all_day_and_rwgps(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    tp_file = tmp_path / "tp.ics"
    out_file = tmp_path / "tp-events.json"
    tp_file.write_text(
        """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:ev-1
SUMMARY:Almanzo 100
LOCATION:Spring Valley, MN
DESCRIPTION:Route https://ridewithgps.com/routes/55443322
DTSTART;VALUE=DATE:20270515
DTEND;VALUE=DATE:20270516
END:VEVENT
END:VCALENDAR
""",
        encoding="utf-8",
    )

    exit_code = main(
        [
            "export-events",
            "--config",
            "config.example.yaml",
            "--tp-ics",
            str(tp_file),
            "--output",
            str(out_file),
        ]
    )
    out = capsys.readouterr().out
    assert exit_code == 0
    assert "Exported 1 event(s)" in out
    payload = json.loads(out_file.read_text(encoding="utf-8"))
    assert payload["format"] == "tp-events-1"
    assert len(payload["events"]) == 1
    ev = payload["events"][0]
    assert ev["title"] == "Almanzo 100"
    assert ev["date"] == "2027-05-15"
    assert ev["all_day"] is True
    assert ev["rwgps_urls"] == ["https://ridewithgps.com/routes/55443322"]


def test_export_failure_preserves_private_output(tmp_path, capsys, monkeypatch):
    output = tmp_path / "tp-events.json"
    output.write_text("previous", encoding="utf-8")
    source = "https://example.invalid/private-feed-key"

    def unavailable(url):
        raise ValueError(url)

    monkeypatch.setattr("tp_scheduler.cli.fetch_ics_text", unavailable)
    args = ["export-events", "--config", "config.example.yaml", "--tp-ics", source, "-o", str(output)]
    assert main(args) == 1
    assert "private-feed-key" not in capsys.readouterr().err
    assert output.read_text(encoding="utf-8") == "previous"
    with pytest.raises(SystemExit) as exc:
        main([*args, "--start-date", "2027-05-02", "--end-date", "2027-05-01"])
    assert exc.value.code == 2
