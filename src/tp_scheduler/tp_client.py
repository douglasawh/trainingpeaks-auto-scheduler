"""Playwright automation client for updating TrainingPeaks workout start times."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any

from tp_scheduler.models import PlaywrightConfig, ScheduledChange, TrainingPeaksConfig
from tp_scheduler.tp_selectors import DEFAULT_SELECTORS, TrainingPeaksSelectors

logger = logging.getLogger(__name__)


class SelectorNotFoundError(RuntimeError):
    """Raised when none of the fallback selectors match an expected TrainingPeaks UI element."""


class SessionStateMissingError(FileNotFoundError):
    """Raised when the saved Playwright storage_state.json file does not exist."""


def _escape_selector_text(value: str) -> str:
    """Escape backslashes and double quotes for safe embedding inside selector strings."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def save_login_session(
    storage_state_path: str | Path,
    calendar_url: str = "https://app.trainingpeaks.com/#calendar",
) -> Path:
    """Open a headed Chromium browser for interactive login and save storage_state.json.

    Never prompts for or stores plaintext passwords; the user authenticates directly
    in the browser window and presses Enter in the terminal once the calendar loads.
    """
    from playwright.sync_api import sync_playwright

    out_path = Path(storage_state_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=False)
        context = browser.new_context()
        page = context.new_page()
        page.goto(calendar_url, wait_until="domcontentloaded")
        print(
            "\nA browser window is open to TrainingPeaks.\n"
            "1. Log in manually (including MFA/SSO if enabled).\n"
            "2. Confirm your TrainingPeaks Calendar is visible.\n"
        )
        input("Press Enter here to save session state and close the browser...")
        context.storage_state(path=str(out_path))
        browser.close()

    return out_path


class TrainingPeaksClient:
    """Updates planned workout start times inside the TrainingPeaks web UI via Playwright."""

    def __init__(
        self,
        tp_config: TrainingPeaksConfig,
        pw_config: PlaywrightConfig,
        *,
        selectors: TrainingPeaksSelectors = DEFAULT_SELECTORS,
        page: Any | None = None,
    ) -> None:
        self.tp_config = tp_config
        self.pw_config = pw_config
        self.selectors = selectors
        self._injected_page = page
        self._debug_dir = Path(pw_config.debug_dir)

    def _capture_debug(self, page: Any, label: str, error: Exception) -> None:
        """Save a screenshot and diagnostic JSON payload on selector or interaction failure."""
        self._debug_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        safe_label = "".join(c if c.isalnum() or c in "-_" else "_" for c in label)[:40]
        screenshot_path = self._debug_dir / f"{stamp}_{safe_label}.png"
        log_path = self._debug_dir / f"{stamp}_{safe_label}.json"

        try:
            page.screenshot(path=str(screenshot_path), full_page=True)
        except Exception as ss_exc:  # pragma: no cover - defensive logging
            logger.warning("Failed to capture debug screenshot: %s", ss_exc)

        payload = {
            "timestamp": stamp,
            "label": label,
            "error": str(error),
            "url": getattr(page, "url", ""),
            "screenshot": str(screenshot_path),
        }
        log_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        logger.error("Saved diagnostic artifacts to %s and %s", screenshot_path, log_path)

    def _first_visible_locator(self, root: Any, candidates: tuple[str, ...], description: str) -> Any:
        """Return the first locator from ``candidates`` that matches at least one visible element."""
        for selector in candidates:
            locator = root.locator(selector).first
            try:
                if locator.count() > 0 and locator.is_visible():
                    return locator
            except Exception:
                continue
        raise SelectorNotFoundError(
            f"Could not locate {description}. Tried selectors: {', '.join(candidates)}"
        )

    def _format_tp_time(self, dt: datetime) -> str:
        """Format a datetime as HH:MM AM/PM (12-hour) for TrainingPeaks start-time input."""
        return dt.strftime("%I:%M %p").lstrip("0")

    def apply_change_on_page(self, page: Any, change: ScheduledChange) -> None:
        """Apply a single workout start-time shift on an already-open TrainingPeaks page."""
        if change.status != "move" or change.proposed_start is None:
            raise ValueError(f"Cannot apply non-move change for '{change.workout.title}'.")

        date_str = change.workout.start.strftime("%Y-%m-%d")
        title = change.workout.title
        safe_title = _escape_selector_text(title)
        new_time_str = self._format_tp_time(change.proposed_start)

        try:
            day_candidates = tuple(tpl.format(date=date_str) for tpl in self.selectors.day_cell_templates)
            day_cell = self._first_visible_locator(page, day_candidates, f"day cell {date_str}")

            card_candidates = tuple(
                tpl.format(title=safe_title) for tpl in self.selectors.workout_card_templates
            )
            card = self._first_visible_locator(day_cell, card_candidates, f"workout card '{title}'")
            card.click(timeout=self.pw_config.timeout_ms)

            modal = self._first_visible_locator(page, self.selectors.workout_modal, "workout quick-view modal")
            time_input = self._first_visible_locator(modal, self.selectors.start_time_input, "start time input")
            time_input.fill(new_time_str, timeout=self.pw_config.timeout_ms)

            save_btn = self._first_visible_locator(modal, self.selectors.save_button, "Save button")
            save_btn.click(timeout=self.pw_config.timeout_ms)
            page.wait_for_timeout(self.pw_config.post_save_delay_ms)
        except Exception as exc:
            self._capture_debug(page, f"update_{date_str}_{title}", exc)
            raise

    def apply_changes(self, changes: list[ScheduledChange]) -> int:
        """Apply all ``move`` changes inside TrainingPeaks and return the count applied."""
        actionable = [c for c in changes if c.status == "move" and c.proposed_start is not None]
        if not actionable:
            return 0

        if self._injected_page is not None:
            for change in actionable:
                self.apply_change_on_page(self._injected_page, change)
            return len(actionable)

        state_path = Path(self.tp_config.storage_state_path)
        if not state_path.is_file():
            raise SessionStateMissingError(
                f"Playwright session state not found at '{state_path}'. "
                "Run `tp-scheduler login` first."
            )

        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=self.pw_config.headless)
            context = browser.new_context(storage_state=str(state_path))
            page = context.new_page()
            try:
                page.goto(self.tp_config.calendar_url, wait_until="domcontentloaded")
                self._first_visible_locator(
                    page, self.selectors.calendar_ready, "TrainingPeaks calendar view"
                )
                for change in actionable:
                    self.apply_change_on_page(page, change)
                return len(actionable)
            finally:
                context.close()
                browser.close()
