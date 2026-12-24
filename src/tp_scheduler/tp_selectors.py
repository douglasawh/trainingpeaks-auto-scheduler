"""Isolated TrainingPeaks web UI selectors.

All CSS / ARIA / text selectors live in this single module so UI drift in
``app.trainingpeaks.com`` can be patched in one place without touching scheduling logic.
Each locator group is ordered from most specific/stable to fallback selectors.

Last reviewed against TrainingPeaks web calendar patterns: 2026-12.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TrainingPeaksSelectors:
    """Ordered fallback selector lists for the TrainingPeaks Calendar UI."""

    # Calendar container confirming authenticated session loaded
    calendar_ready: tuple[str, ...] = (
        '[data-cy="calendar-container"]',
        ".calendarContainer",
        "#calendar",
        '[role="main"]',
    )

    # Quick-view / workout detail dialog after clicking a workout card
    workout_modal: tuple[str, ...] = (
        '[data-cy="workout-quick-view"]',
        ".workoutQuickView",
        '[role="dialog"]',
    )

    # Start time input inside the workout quick-view / edit form
    start_time_input: tuple[str, ...] = (
        '[data-cy="planned-start-time"]',
        'input[name="startTime"]',
        'input[placeholder*="Start Time" i]',
        'input[aria-label*="start time" i]',
        ".startTimeInput input",
    )

    # Save / Close button persisting workout edits
    save_button: tuple[str, ...] = (
        '[data-cy="save-and-close"]',
        'button:has-text("Save & Close")',
        'button:has-text("Save")',
    )

    # Close button when aborting/cleanup
    close_button: tuple[str, ...] = (
        '[data-cy="close-modal"]',
        'button[aria-label="Close"]',
        'button:has-text("Close")',
    )

    # Date cell attribute patterns (formatted with YYYY-MM-DD)
    day_cell_templates: tuple[str, ...] = (
        '[data-date="{date}"]',
        '[data-cy="day-{date}"]',
        '.dayContainer[data-date="{date}"]',
    )

    # Workout card selectors scoped within a day cell
    workout_card_templates: tuple[str, ...] = (
        '.activityHeader:has-text("{title}")',
        '[data-cy="workout-card"]:has-text("{title}")',
        'h6:has-text("{title}")',
        'text="{title}"',
    )


DEFAULT_SELECTORS = TrainingPeaksSelectors()
