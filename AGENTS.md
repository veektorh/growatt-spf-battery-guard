# Agent Guide

This file is for coding agents working on this repository. Read it before editing.

## Mission

This project automates battery-preservation mode switching for a Growatt SPF inverter through the Growatt/ShinePhone cloud API. It is safety-sensitive because some commands can change inverter output-source mode.

## Picking Up Work

- Open tasks live in the `Next Up` section at the top of `ROADMAP.md`. Read it at the start of a session; if the user has not named a task, offer the first one whose status is ready. Answered questions sit in `Settled Decisions` and shipped acceptance conditions in `Standing Watches`; both are records, not work, and a watch only becomes work when its stated condition fires.
- Each task states its evidence, steps, and what done means, so it can be picked up without the conversation that created it. Statuses marked read-only need no approval to investigate; anything that changes inverter mode timing still needs the owner's go-ahead before merging.
- When you finish a task, remove it from `Next Up` in the same pull request: record the closure in `P1`, and move an answered question or a shipped watch to its own section with the verdict and the measurements that produced it. When you find or defer something, add it to `Next Up` in the same format rather than leaving it in chat.
- Morning reads are not daily. Run the manual morning read (the `growatt-morning-read` skill) when `morning-watch` posts to Discord, on the morning after a change to inverter mode timing ships, or once a week to check for slow drift. Drift means the load estimate against actual load, top-up windows that over- or under-charge, and threshold changes between the evening plan and the morning jobs. `morning-watch --date YYYY-MM-DD` replays any morning still in history.
- Keep entries public-safe, like every other file here.

## Development Workflow

- Do all implementation, tests, commits, and branch work in the local checkout at `/home/victor/work/personal/automation`.
- Treat `/home/ubuntu/automation` on the VPS as the production/runtime checkout: use it only for deployment and read-only operational checks, not code edits. The host is the shared VPS, SSH alias `growatt`; public entry is `https://energy.vbolum.com` (nginx basic auth). Inventory: Basecamp `reference/infrastructure/server.md`.
- The old VPS development clone at `/home/ubuntu/automation-dev` is no longer the normal development workspace. Use it only when the user explicitly requests server-side development.
- Publish changes through a focused pull request and run the required verification. Merges to `main` deploy through `.github/workflows/deploy-production.yml`; verify that workflow and the production health checks rather than editing production code directly.
- This repo overrides the user-level explicit-ask gate: commit, push, branch, and open or update the pull request yourself as part of finishing a task. Merge without asking when the change does not alter inverter mode timing and CI is green; anything mode-timing still needs the owner's go-ahead. Never force-push.

## Safety Rules

- Never commit `.env`, credentials, Discord webhook URLs, real Growatt plant/device IDs, generated probe data, logs, state files, `dashboard.html`, or local override files.
- Do not add personal domains, real IP addresses, exact weather coordinates, usernames, passwords, serial numbers, or webhook tokens to docs, tests, fixtures, or examples.
- Do not run live mode-changing commands such as `preserve-battery`, `return-sbu`, `watchdog-sbu`, or scheduled jobs unless the user explicitly asks and the current `.env`/`DRY_RUN` state is understood.
- Prefer read-only checks while developing: `validate-schedule`, `health-check`, parser tests, unit tests, and dry-run command paths.
- Keep schedule edits conservative. After changing `schedule.json` or schedule validation logic, run `python growatt_power_guard.py validate-schedule`.
- Keep dashboard refresh intervals at or above the built-in minimum unless using `--once`; avoid changes that increase Growatt API polling frequency.

## Repo Map

- `growatt_power_guard.py`: thin shim that imports and re-exports all public symbols from `growatt_guard/`. Keep it a pure re-export; add no logic here.
- `growatt_guard/cli.py`: argparse parser, command dispatch, and `main()`.
- `growatt_guard/config.py`: `.env` loading and `Config`.
- `growatt_guard/exceptions.py`: `GrowattGuardError`; imported by helpers to avoid circular imports with the shim.
- `growatt_guard/growatt_api.py`: Growatt session/device coordination, status probing, mode writes, and verification.
- `growatt_guard/growatt_telemetry.py`: pure recursive telemetry extraction, normalization, runtime estimates, and bypass detection.
- `growatt_guard/schedule.py`: cron parsing, schedule validation/lint, named estate profiles (shared jobs plus per-profile outages/jobs), and the canonical effective-job model.
- `growatt_guard/schedule_profiles.py`: active-profile status and switching commands (CLI and Discord route).
- `growatt_guard/schedule_views.py`: calendar and preview JSON/terminal presentation.
- `growatt_guard/schedule_overrides.py`: override persistence/mutation commands and date-scoped outage-profile presets (skip-all, maintenance, health-only).
- `growatt_guard/modes.py`: core inverter mode commands (`preserve-battery`, `force-utility`, `return-sbu`, `watchdog-sbu`), scheduled dispatch, charge-rate estimation, and `test-discord`.
- `growatt_guard/topup.py`: auto-topup planning, canonical hold persistence, completion policies, and Utility adoption.
- `growatt_guard/alerts.py`: battery, bypass, runtime, and avoidable-Utility-waste alert commands.
- `growatt_guard/morning_watch.py`: read-only `morning-watch` check of the open roadmap watch conditions over the last night and morning.
- `growatt_guard/reports.py`: daily/weekly/monthly summaries, log rotation, audit pruning, and weather-threshold reporting.
- `growatt_guard/pause.py`: pause/resume state checks and the mode-command lock (`ensure_not_paused`, `run_with_command_lock`).
- `growatt_guard/outage_days.py`: outage-day mode (`all`/`weekdays`) state, gate (`ensure_outage_day`), and `set-outage-days` commands that skip mode-changing jobs on non-outage days.
- `growatt_guard/health.py`: `health-check` command and health report formatting.
- `growatt_guard/app_health.py`: local application health streaks, Discord alerts, and bounded Docker recovery.
- `growatt_guard/dashboard.py`: dashboard HTML renderer and compatibility exports.
- `growatt_guard/dashboard_metrics.py`: normalized typed metrics and local metric history.
- `growatt_guard/daily_generation.py`: append-only finalized daily solar totals from verified history and late-day observability.
- `growatt_guard/solar_cap.py`: the full-battery solar-cap predicate shared by the Now-tab row, the ledger's capped minutes, and the daily summary.
- `growatt_guard/dashboard_insights.py` / `dashboard_planning.py`: dashboard risk, reconciliation, recommendations, and energy planning.
- `growatt_guard/dashboard_viewmodel.py`: the canonical JSON/view-model assembly boundary.
- `growatt_guard/dashboard_render_components.py`: reusable HTML presentation components.
- `growatt_guard/dashboard_service.py`: refresh orchestration, stale alerts, and static serving.
- `growatt_guard/assets/`: packaged dashboard CSS and JavaScript sources.
- `growatt_guard/pvoutput.py`: PVOutput field extraction, upload, retry without extended fields, and upload state.
- `growatt_guard/pvoutput_backfill.py`: preview-first Growatt daily-history import, PVOutput reconciliation, and guarded historical upload.
- `growatt_guard/energy_history_import.py`: preview-first fill of past days' load and Utility in the daily ledger from a Growatt website chart export.
- `growatt_guard/discord_control.py`: optional private Discord control bot; keep commands allowlisted and route writes through existing CLI commands. `/growatt_dashboard` renders a live embed from `status` subprocess output without posting raw text to the channel.
- `growatt_guard/audit.py`: mode decision CSV audit trail, daily summary, weekly summary, and log counters.
- `growatt_guard/notifications.py`: Discord embed delivery and Growatt cloud failure streak tracking. All notifications use `send_discord_embed`; `send_discord_message` is for plain-text test messages only.
- `growatt_guard/state.py`: local state files, pause state, alert state, command locks, and timestamps.
- `growatt_guard/backups.py`: selective local backup/restore with strict validation for any active Utility hold.
- `growatt_guard/operational_status.py`: shared SBU-guard and forecast-calibration status for health, preflight, service, and dashboard views.
- `growatt_guard/weather.py`: Open-Meteo forecast fetch, weather-aware threshold decisions, and season profiles (rainy April–October / dry November–March for Lagos). Enable with `SEASON_PROFILES_ENABLED=true`.
- `growatt_guard/forecast_calibration.py`: local day-ahead PV forecast history, completed-day actual reconciliation, and read-only calibration recommendations.
- `tests/`: unittest coverage split across modules — `test_growatt_power_guard.py` (integration/command behavior), `test_notifications.py` (embed builders), `test_growatt_api.py` (API extraction helpers), `test_schedule.py` (schedule logic), `test_dashboard.py` (dashboard generation), `test_cli.py` (CLI parsing), and others.
- `schedule.json`: source of truth for cloud cron jobs.
- `schedule_overrides.example.json`: public-safe template for temporary local date overrides.
- `RUNBOOK.md`: operations guide for the VPS.
- `ROADMAP.md`: backlog of improvement and enhancement ideas.
- `PUBLIC_RELEASE_CHECKLIST.md`: public-repo hygiene checks.

## Local Verification

Run these before committing code changes:

```bash
python -m py_compile growatt_power_guard.py growatt_guard/*.py
python -m unittest discover -s tests
python growatt_power_guard.py validate-schedule
git diff --check
```

For docs-only changes, at minimum run:

```bash
git diff --check
```

Before pushing public docs or examples, also search for secrets or personal values:

```bash
rg -n "GROWATT_USERNAME|GROWATT_PASSWORD|GROWATT_PLANT_ID|GROWATT_DEVICE_SN|GROWATT_API_TOKEN|discord.com/api/webhooks|WEATHER_LAT|WEATHER_LON" .
```

Expected matches should be placeholders in `.env.example`, README/RUNBOOK examples, or public release checklist text. Do not commit real values.

## Deployment Notes

Merging to `main` deploys production: `.github/workflows/deploy-production.yml`
runs on CI completion for `main` and calls the VPS deploy script with the
verified SHA. The script installs a release under
`~/automation/.deploy/releases/<sha>` and repoints `~/automation/.deploy/current`
at it; cron runs `.deploy/current/growatt-guard` with
`GROWATT_GUARD_HOME=<release>` and `GROWATT_GUARD_DATA_DIR=~/automation`.

A release holds no source tree — only `.venv`, `growatt-guard`, `schedule.json`,
`DATA_ROOT`, and `RELEASE` — so the checkout's
`.venv/bin/python growatt_power_guard.py` form does not exist there and runs
stale source if used. Verify a deploy with the console script:

```bash
cd ~/automation
cat .deploy/current/RELEASE
GROWATT_GUARD_HOME=$PWD/.deploy/current GROWATT_GUARD_DATA_DIR=$PWD \
  .deploy/current/growatt-guard validate-schedule
GROWATT_GUARD_HOME=$PWD/.deploy/current GROWATT_GUARD_DATA_DIR=$PWD \
  .deploy/current/growatt-guard health-check
```

After changing `schedule.json`, reinstall cron from the running release so the
installed jobs match what shipped:

```bash
cd ~/automation
GROWATT_GUARD_RUNTIME_ROOT=$PWD/.deploy/current ./install_cloud_cron.sh
```

Merge one PR at a time. A deploy queued for a SHA that `main` has advanced past
fails the release guard ("does not match requested release") and deploys
nothing; retrigger CI for the current head instead of forcing the old run.

After changing dashboard service/proxy scripts, review `RUNBOOK.md` and the installer scripts together.

## Design Expectations

- Keep modules focused. Put new logic beside the owner module listed above instead of growing `growatt_power_guard.py`.
- Preserve command names and public imports from `growatt_power_guard.py` when reasonable; tests and user scripts may import from it.
- Use structured JSON parsing for schedules, state, and API responses.
- Keep tests offline. Tests must not call Growatt, Discord, Open-Meteo, cron, systemd, or external networks.
- Use placeholders in docs and examples.
- Keep shell installer scripts idempotent and readable.
- Avoid broad refactors when a narrow change is enough.
