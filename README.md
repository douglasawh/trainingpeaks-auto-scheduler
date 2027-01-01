# trainingpeaks-auto-scheduler

**Pull requests are welcome!** I’d love help with scheduling edge cases, calendar compatibility, and documentation. Please use synthetic calendar data in examples and tests.

Automatically detect conflicts between planned TrainingPeaks workouts and your Google Calendar busy blocks, then shift conflicting workout start times directly inside the TrainingPeaks web UI via Playwright so **FuelIn** updates automatically.

Licensed under the **GNU Affero General Public License v3.0 (AGPL-3.0)** — see [`LICENSE`](LICENSE).

## Why Shift Inside TrainingPeaks?

FuelIn reads planned sessions (including start times, duration, and intensity) directly from your connected TrainingPeaks calendar to calculate pre-, during-, and post-workout carbohydrate, protein, and fat targets. Moving a workout's start time in TrainingPeaks keeps your training calendar as the single source of truth and lets FuelIn's two-way sync recalculate meal timing automatically without duplicating edits across apps.

## Architecture

- **Scheduling & Conflict Engine** (`src/tp_scheduler/ics_parser.py`, `scheduler.py`, `models.py`) — Pure Python, fully unit-testable. Parses TrainingPeaks and Google Calendar `.ics` feeds, handles timezones (`America/Chicago` by default, DST-aware via `zoneinfo`), detects overlaps with configurable buffers, respects daily bounds/preferred windows/blackouts, and avoids colliding rescheduled workouts with other workouts.
- **Isolated Playwright Selector Layer** (`src/tp_scheduler/tp_selectors.py`, `tp_client.py`) — All TrainingPeaks web UI CSS/ARIA/text selectors live in `tp_selectors.py` with ordered fallback chains. Failures automatically save a full-page screenshot and JSON diagnostic log to `debug_screenshots/`.
- **CLI** (`src/tp_scheduler/cli.py`) — Entrypoint `tp-scheduler` supporting `login`, `check-config`, `export-events` and `sync` (defaults to `--dry-run`; requires explicit `--apply` to edit TrainingPeaks).

## Quickstart (macOS)

```bash
git clone https://github.com/douglasawh/trainingpeaks-auto-scheduler.git
cd trainingpeaks-auto-scheduler

python3 -m venv .venv
source .venv/bin/activate

pip install -e ".[dev]"
playwright install chromium
```

### 1. Configure feeds and preferences

Copy the example config and create a local `.env` file (both are gitignored):

```bash
cp config.example.yaml config.yaml
cat <<'EOF' > .env
TP_ICS_URL="https://www.trainingpeaks.com/ical/YOUR_PRIVATE_TOKEN.ics"
GCAL_PRIMARY_ICS_URL="https://calendar.google.com/calendar/ical/YOUR_SECRET_ADDRESS/basic.ics"
EOF
```

Load your environment variables before running the CLI:

```bash
set -a; source .env; set +a
tp-scheduler check-config --config config.yaml
```

> **Where to find the ICS URLs:**
> - **TrainingPeaks** (Premium Athlete account): *Settings → Calendar → Calendar Export*
> - **Google Calendar**: *Settings → Select calendar → Integrate calendar → Secret address in iCal format*
>
> Optional **Google Calendar API** support: `src/tp_scheduler/ics_parser.py` defines a `GoogleCalendarHook` protocol. If you prefer OAuth over secret iCal URLs, implement `fetch_busy_blocks(...)` using `google-api-python-client` with credentials stored strictly outside this repository.

### 2. Log in interactively (no passwords stored)

```bash
tp-scheduler login --config config.yaml
```

A headed Chromium browser opens to `app.trainingpeaks.com`. Log in manually (including SSO/MFA), verify your calendar loads, and press **Enter** in your terminal. Session cookies are saved locally to `storage_state.json` (gitignored).

### 3. Dry-run vs. Apply

Dry-run is the default and **never** mutates TrainingPeaks:

```bash
tp-scheduler sync --config config.yaml
```

Review the proposed shifts, then explicitly pass `--apply` to push updates into TrainingPeaks:

```bash
tp-scheduler sync --config config.yaml --apply
```

For quick offline testing against local `.ics` files:

```bash
tp-scheduler sync --config config.example.yaml \
  --tp-ics path/to/tp.ics \
  --gcal-ics path/to/gcal.ics \
  --start-date 2026-12-23
```

## Export a calendar to Gravel Scout

Run the following with a local calendar and the example timezone settings, or use
`--config config.yaml` without `--tp-ics` for the configured feed.

```bash
tp-scheduler export-events --config config.example.yaml --tp-ics calendar.ics -o tp-events.json
```

Use `--start-date YYYY-MM-DD` and `--end-date YYYY-MM-DD` for an inclusive date window.
The export includes all-day events, converts timed entries to the configured timezone,
skips cancelled entries and extracts RideWithGPS links. It makes no scheduling changes.
Keep the JSON private. It includes names, locations, dates and descriptions. Import it
under **Match RideWithGPS route / GPX** in Gravel Scout or pass it to the local digest.

## Optional Scheduling (macOS `launchd` / `cron`)

Run a daily dry-run or morning apply job at 05:30 local time.

**`cron` example** (`crontab -e`):

```cron
30 5 * * * cd /path/to/trainingpeaks-auto-scheduler && set -a && . ./.env && set +a && .venv/bin/tp-scheduler sync --config config.yaml --apply >> logs/scheduler.log 2>&1
```

**`launchd` example** (`~/Library/LaunchAgents/com.local.tp-scheduler.plist`):

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.local.tp-scheduler</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/zsh</string>
    <string>-lc</string>
    <string>cd /path/to/trainingpeaks-auto-scheduler &amp;&amp; set -a &amp;&amp; source .env &amp;&amp; set +a &amp;&amp; .venv/bin/tp-scheduler sync --config config.yaml --apply</string>
  </array>
  <key>StartCalendarInterval</key>
  <dict>
    <key>Hour</key><integer>5</integer>
    <key>Minute</key><integer>30</integer>
  </dict>
  <key>StandardOutPath</key><string>/path/to/trainingpeaks-auto-scheduler/logs/stdout.log</string>
  <key>StandardErrorPath</key><string>/path/to/trainingpeaks-auto-scheduler/logs/stderr.log</string>
</dict>
</plist>
```

Load it with `launchctl load ~/Library/LaunchAgents/com.local.tp-scheduler.plist`.

## Development & Tests

```bash
python -m compileall -q src tests scripts
ruff check src tests scripts
pytest -v
python scripts/check_policy.py
```

## Security, Selector Maintenance & Terms of Service Notes

- **Secrets & privacy:** Never commit `.env`, `config.yaml`, `storage_state.json`, OAuth tokens, private ICS URLs, or `debug_screenshots/`.
- **Selector drift:** Because TrainingPeaks does not offer an open write API for individual athletes to adjust workout start times, this tool automates the web UI directly. When TrainingPeaks ships UI updates, selectors may need updating in **`src/tp_scheduler/tp_selectors.py`**. Check `debug_screenshots/` for the captured PNG and JSON diagnostic log whenever a selector fails.
- **Session expiration:** If TrainingPeaks invalidates cookies or prompts for re-authentication, re-run `tp-scheduler login`.
- **Terms of Service:** Automated browser interaction with third-party web applications may fall under TrainingPeaks' Terms of Service restrictions regarding scraping or automated access. Use this project responsibly for your own personal account at low frequency (e.g., once daily), and review TrainingPeaks' current Terms of Service before enabling unattended `--apply` runs.

## Compliance

GitHub Actions CI runs `pytest`, `ruff`, syntax compilation, and a dedicated **Policy Check** job (`scripts/check_policy.py`) enforcing AGPL-3.0 licensing, secret hygiene, and repository tooling policy.
