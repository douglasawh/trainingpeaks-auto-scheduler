"""Command-line interface for tp-scheduler."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from tp_scheduler.config import ConfigError, load_config
from tp_scheduler.ics_parser import fetch_ics_text, parse_busy_blocks, parse_tp_workouts
from tp_scheduler.models import AppConfig, BusyBlock, ScheduledChange
from tp_scheduler.scheduler import plan_reschedules
from tp_scheduler.tp_client import TrainingPeaksClient, save_login_session


def _format_change_report(changes: list[ScheduledChange], *, apply_mode: bool) -> str:
    if not changes:
        return "No conflicting TrainingPeaks workouts found in the lookahead window."

    mode_label = "APPLY" if apply_mode else "DRY RUN (no changes made to TrainingPeaks)"
    lines = [f"TrainingPeaks Schedule Check — {mode_label}", "=" * 60]

    for ch in changes:
        w = ch.workout
        day_str = w.start.strftime("%Y-%m-%d")
        old_span = f"{w.start.strftime('%H:%M')}–{w.end.strftime('%H:%M')}"
        conflict_names = ", ".join(f"{b.title} ({b.source})" for b in ch.conflicts)
        if ch.status == "move" and ch.proposed_start and ch.proposed_end:
            new_span = f"{ch.proposed_start.strftime('%H:%M')}–{ch.proposed_end.strftime('%H:%M')}"
            shift = f"{ch.shift_minutes:+d}m" if ch.shift_minutes is not None else ""
            lines.append(
                f"[MOVE] {day_str} | {w.title}: {old_span} -> {new_span} ({shift}) | "
                f"conflicts: {conflict_names}"
            )
        else:
            lines.append(
                f"[UNPLACEABLE] {day_str} | {w.title}: {old_span} | "
                f"conflicts: {conflict_names} | {ch.reason}"
            )

    moves = sum(1 for c in changes if c.status == "move")
    unplaceable = sum(1 for c in changes if c.status == "unplaceable")
    lines.append("-" * 60)
    lines.append(f"Summary: {moves} to move, {unplaceable} unplaceable.")
    if not apply_mode and moves > 0:
        lines.append("Re-run with --apply to push these start-time updates into TrainingPeaks.")
    return "\n".join(lines)


def _load_inputs(
    cfg: AppConfig,
    *,
    tp_ics_override: str | None = None,
    gcal_ics_overrides: list[str] | None = None,
    reference_date: date | None = None,
) -> tuple[list[ScheduledChange], list[BusyBlock]]:
    tz = ZoneInfo(cfg.timezone)
    start_day = reference_date or datetime.now(tz).date()
    end_day = start_day + timedelta(days=cfg.scheduling.lookahead_days - 1)

    tp_source = tp_ics_override or cfg.trainingpeaks.ics_url
    tp_text = fetch_ics_text(tp_source)
    workouts = parse_tp_workouts(
        tp_text,
        cfg.timezone,
        start_date=start_day,
        end_date=end_day,
    )

    busy_blocks: list[BusyBlock] = []
    if gcal_ics_overrides:
        for idx, path_or_url in enumerate(gcal_ics_overrides, start=1):
            text = fetch_ics_text(path_or_url)
            busy_blocks.extend(
                parse_busy_blocks(
                    text,
                    f"override-{idx}",
                    cfg.timezone,
                    start_date=start_day,
                    end_date=end_day,
                    skip_all_day=cfg.scheduling.skip_all_day_busy,
                )
            )
    else:
        for cal in cfg.calendars:
            if cal.type != "ics":
                raise ConfigError(
                    f"Calendar '{cal.name}' uses type '{cal.type}'. "
                    "Supply a custom GoogleCalendarHook implementation (see README.md)."
                )
            if not cal.ics_url:
                raise ConfigError(f"Calendar '{cal.name}' is missing ics_url.")
            text = fetch_ics_text(cal.ics_url)
            busy_blocks.extend(
                parse_busy_blocks(
                    text,
                    cal.name,
                    cfg.timezone,
                    start_date=start_day,
                    end_date=end_day,
                    skip_all_day=cfg.scheduling.skip_all_day_busy,
                )
            )

    changes = plan_reschedules(
        workouts,
        busy_blocks,
        cfg.scheduling,
        tz_name=cfg.timezone,
    )
    return changes, busy_blocks


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tp-scheduler",
        description="Shift conflicting TrainingPeaks workout start times so FuelIn updates automatically.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    login_cmd = sub.add_parser("login", help="Open a browser to log in and save storage_state.json.")
    login_cmd.add_argument("--config", default="config.yaml", help="Path to YAML config file.")

    check_cmd = sub.add_parser("check-config", help="Validate YAML config syntax and structure.")
    check_cmd.add_argument("--config", default="config.yaml", help="Path to YAML config file.")

    sync_cmd = sub.add_parser("sync", help="Detect conflicts and optionally shift workouts in TrainingPeaks.")
    sync_cmd.add_argument("--config", default="config.yaml", help="Path to YAML config file.")
    sync_cmd.add_argument("--tp-ics", help="Override TrainingPeaks ICS URL or local file path.")
    sync_cmd.add_argument(
        "--gcal-ics",
        action="append",
        help="Override Google Calendar ICS URL or local file path (repeatable).",
    )
    sync_cmd.add_argument(
        "--start-date",
        help="Optional ISO start date (YYYY-MM-DD) for deterministic testing.",
    )
    mode_group = sync_cmd.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Print proposed workout shifts without mutating TrainingPeaks (default).",
    )
    mode_group.add_argument(
        "--apply",
        action="store_true",
        help="Actually update conflicting workout start times in TrainingPeaks.",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    client_factory: type[TrainingPeaksClient] = TrainingPeaksClient,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "check-config":
        cfg = load_config(args.config, allow_missing_env=True)
        print(
            f"Config OK: timezone={cfg.timezone}, calendars={len(cfg.calendars)}, "
            f"buffer={cfg.scheduling.buffer_minutes}m, lookahead={cfg.scheduling.lookahead_days}d"
        )
        return 0

    if args.command == "login":
        cfg = load_config(args.config, allow_missing_env=True)
        out = save_login_session(
            cfg.trainingpeaks.storage_state_path,
            cfg.trainingpeaks.calendar_url,
        )
        print(f"Saved Playwright session state to {Path(out).resolve()}")
        return 0

    if args.command == "sync":
        allow_missing = bool(args.tp_ics and args.gcal_ics)
        cfg = load_config(args.config, allow_missing_env=allow_missing)
        ref_date = date.fromisoformat(args.start_date) if args.start_date else None
        changes, _ = _load_inputs(
            cfg,
            tp_ics_override=args.tp_ics,
            gcal_ics_overrides=args.gcal_ics,
            reference_date=ref_date,
        )
        apply_mode = bool(args.apply)
        print(_format_change_report(changes, apply_mode=apply_mode))
        if apply_mode:
            client = client_factory(cfg.trainingpeaks, cfg.playwright)
            applied = client.apply_changes(changes)
            print(f"Applied {applied} workout start-time update(s) in TrainingPeaks.")
        return 0

    return 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
