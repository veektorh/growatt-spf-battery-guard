# Growatt Automation Runbook

## Which tree to run

Production runs the deployed release, not this checkout: cron calls
`~/automation/.deploy/current/growatt-guard` with `GROWATT_GUARD_HOME=<release>`
and `GROWATT_GUARD_DATA_DIR=~/automation`. On the VPS, run a command against
what is actually live with:

```bash
GROWATT_GUARD_HOME=$PWD/.deploy/current GROWATT_GUARD_DATA_DIR=$PWD \
  .deploy/current/growatt-guard <command>
```

The `.venv/bin/python growatt_power_guard.py <command>` form used below reads
this checkout's source and writes to the same data root, so use it for local
work rather than to inspect what production is running. The deployed commit is
whatever `.deploy/current/RELEASE` names.

## Current Schedule

```text
06:10 daily       post Discord health report
06:30 daily       preserve-battery if SOC is below 50%
07:55 daily       return to SBU before the 08:00 outage
08:01 daily       verify SBU and retry once if needed
12:30 daily       catch a battery that has not recovered by noon
13:30 daily       begin conditional afternoon battery preservation
14:00 daily       retry if SOC became low after the first check
14:30 daily       final preserve check before the afternoon outage
15:25 daily       return to SBU before the 15:30 outage
15:31 daily       verify SBU and retry once if needed
```

Mode jobs run daily in cron. `preserve-battery` skips itself on days the active
profile declares no cuts; `return-sbu` and `watchdog-sbu` always run. With
`set-outage-days auto` (recommended) the gate follows the profile's outage
windows, so switching profiles needs no outage-day change:

```bash
.venv/bin/python growatt_power_guard.py set-outage-days auto
.venv/bin/python growatt_power_guard.py outage-status      # mode, source, next 7 days
```

```text
12:20 daily       post only if last night or this morning fired a roadmap watch
21:00 daily       post Discord daily summary
*/30 always       alert once if battery SOC drops below 30%
*/20 18-23,0-5   start evening/night auto-topup only if needed
21:20 Sundays     post weekly operational review
*/10 always       complete an expired auto-topup and return to SBU
21:10 Sundays     post weekly performance summary
00:10 daily       prune old generated probe/temp files
00:20 monthly     prune audit CSV rows older than retention
```

## Key Commands

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py status
.venv/bin/python growatt_power_guard.py test-discord
.venv/bin/python growatt_power_guard.py preserve-battery
.venv/bin/python growatt_power_guard.py return-sbu
.venv/bin/python growatt_power_guard.py watchdog-sbu
.venv/bin/python growatt_power_guard.py daily-summary
.venv/bin/python growatt_power_guard.py morning-watch --date 2026-12-04   # read-only watch check
.venv/bin/python growatt_power_guard.py weekly-summary
.venv/bin/python growatt_power_guard.py monthly-summary
.venv/bin/python growatt_power_guard.py rotate-logs
.venv/bin/python growatt_power_guard.py weather-threshold
.venv/bin/python growatt_power_guard.py validate-schedule
.venv/bin/python growatt_power_guard.py health-check
.venv/bin/python growatt_power_guard.py health-check --notify
.venv/bin/python growatt_power_guard.py ops-review --days 7
.venv/bin/python growatt_power_guard.py ops-review --days 7 --json
.venv/bin/python growatt_power_guard.py battery-alert
.venv/bin/python growatt_power_guard.py runtime-alert
.venv/bin/python growatt_power_guard.py auto-topup-check
.venv/bin/python growatt_power_guard.py topup-complete-check
.venv/bin/python growatt_power_guard.py estimate-charge-rate --wait-seconds 900
.venv/bin/python growatt_power_guard.py dashboard
.venv/bin/python growatt_power_guard.py pause --hours 6 --reason "maintenance"
.venv/bin/python growatt_power_guard.py pause-status
.venv/bin/python growatt_power_guard.py resume
.venv/bin/python growatt_power_guard.py set-outage-days auto
.venv/bin/python growatt_power_guard.py outage-status
.venv/bin/python growatt_power_guard.py clear-login-cooldown
.venv/bin/python growatt_power_guard.py schedule-preview
.venv/bin/python growatt_power_guard.py schedule-preview --days 14
.venv/bin/python growatt_power_guard.py run-scheduled morning-preserve --dry-plan
```

`weekly-summary` includes threshold tuning guidance based on the last 7 days of
audit rows, including lowest SOC, near-cutoff readings, and auto-topup behavior.
`ops-review --days 7` is a read-only operational review of the latest dashboard
snapshot, sunrise plan, mode audit rows, topup activity, estimated grid charge,
target-reached, expired, legacy, and unclosed topup closures, failures, current
automation state, last mode change, stale command locks, and trends versus the
previous equivalent window. Its outcome scorecard compares planned and actual
duration, SOC, load, charge-rate, and measured grid-import evidence, and requires
three comparable completed top-ups before tuning advice. Missing metric coverage
stays visible instead of being estimated. Expired or unclosed top-ups and stale
locks produce WARN recommendations. Add `--notify` to post the review to Discord;
delivery failure exits with an error. The weekly Sunday schedule posts this review
at 21:20.

## Pause Automation

Pause mode prevents scheduled mode changes while still allowing read-only checks, summaries, alerts, and dashboard generation:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py pause --hours 6 --reason "maintenance"
.venv/bin/python growatt_power_guard.py pause-status
.venv/bin/python growatt_power_guard.py resume
```

## Estate Profiles

`schedule.json` groups outage-timed mode jobs into named profiles. Switch the
active profile without editing the file or reinstalling cron; the choice is
stored in `state/schedule_profile.json` and applies on the next cron tick:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py profiles
.venv/bin/python growatt_power_guard.py set-profile estate-16h --reason "estate notice"
.venv/bin/python growatt_power_guard.py schedule-preview --days 7
```

`set-profile` also posts to Discord, and `/growatt_profile` does the same from
the control channel. The dashboard's Estate Profile card previews the target's
outage windows and preserve/mode jobs and requires **Confirm switch** before
writing; it is a write endpoint, so keep the dashboard behind its basic-auth
proxy. Cron installs every profile's variants as
`run-scheduled --profile <name> <job-id>`; inactive variants exit immediately.
After editing profile outage windows or job times, run `validate-schedule` and
reinstall cron.

Every profile has weekend cuts, so run `set-outage-days auto` and let the
active profile decide. `estate-19h` has a weekend morning cut only: its
afternoon jobs carry `* * 1-5` because the outage-day gate is per day, not per
window. `set-profile` warns when a manual `all`/`weekdays` mode contradicts the
profile you just switched to.

### Adding or changing an estate schedule

When the estate publishes a new rationing notice:

1. **Resolve the wording before editing anything.** Confirm whether the listed
   blocks are powered windows or cut windows, and which day types they apply to.
   Check the arithmetic: a "16 hours weekday / 18 hours weekend" plan must mean
   `24 - cuts = 16/18`. If the arithmetic and the listed blocks disagree, stop
   and ask the estate. Reading it backwards can put an overnight block on the
   battery.
2. **Add a profile; do not overwrite the active one.** Copy the closest profile
   in `schedule.json`, give it a new key and label, and put the notice wording
   in its `description`. Keep the previous profile until the notice is
   confirmed so switching back is one command.
3. **Build the mode jobs around the cut boundaries.**
   - Morning cut: preserve at 06:00/06:30/06:40 for an 08:00 cut; `return-sbu`
     5 minutes before, `watchdog-sbu` 1 minute after.
   - Afternoon cut: start preserve at the restoral time + 5 minutes and repeat
     about every 30 minutes through the supply window; `return-sbu` 5 minutes
     before the cut, watchdog 1 minute after. Do not leave the only preserve in
     the last 30 minutes of the window — a dark day needs the full restoral
     period to charge.
   - Use `* * 1-5` for weekday jobs and `* * 0,6` for weekend jobs. Job ids may
     repeat across profiles, but must not collide with a shared job id.
   - If a day type has fewer cut windows than the other, scope its extra jobs by
     day of week: the outage-day gate answers "does this day have any cut", so a
     weekday-only afternoon job left on `* * *` would import grid on a
     weekend-morning-only profile.
4. **Check the limits before switching.** `AUTO_TOPUP_SUNRISE_FLOOR_SOC` must
   sit above `EMERGENCY_SOC` (live: 35 vs 30), otherwise the overnight plan aims
   at the alarm line. Confirm `BATTERY_CAPACITY_WH`, `BATTERY_BMS_CUTOFF_SOC`,
   and the preserve thresholds still match the bank. A daylight cut needs
   roughly `load_kw × hours` kWh above the cutoff; the battery has
   `BATTERY_CAPACITY_WH × (soc - cutoff) / 100` usable kWh.
5. **Validate and preview both day types.**
   ```bash
   .venv/bin/python growatt_power_guard.py validate-schedule
   .venv/bin/python growatt_power_guard.py schedule-preview --days 8
   ./install_cloud_cron.sh --dry-run
   ```
   `validate-schedule` lints every inactive profile too; preview a weekday and a
   weekend to confirm crons, restoral windows, and return/watchdog placement.
6. **Deploy, then verify the installed count.** After deploy, `health-check`
   must report `N jobs across M profile(s)` and
   `crontab -l | grep -c growatt-power-guard` must equal the installer's line
   count.
7. **Switch only when the estate actually changes.** Use `set-profile` or the
   dashboard confirmation sheet. With `set-outage-days auto` the outage-day gate
   follows the new profile automatically. If the notice changes again, switch
   back — every profile's cron variants are already installed, so no reinstall is
   needed.

For a one-off change (holiday, maintenance, a single cancelled cut), use
`schedule-override` date overrides instead of editing a profile.

## Outage Days

The estate occasionally cancels or reinstates weekend power cuts. Only
`preserve-battery` is outage-gated: it imports grid, so it must not run on a day
with no scheduled cut. `return-sbu` and `watchdog-sbu` always run — they never
import grid, and they are what closes a Utility hold (including an evening
top-up that ends on a non-outage day).

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py set-outage-days auto       # follow the active profile (recommended)
.venv/bin/python growatt_power_guard.py set-outage-days all        # preserve every day (manual override)
.venv/bin/python growatt_power_guard.py set-outage-days weekdays   # Mon-Fri only (manual override)
.venv/bin/python growatt_power_guard.py outage-status              # mode, authority, next 7 days
```

`outage-status` names the authority in force (`profile:<name>` for `auto`,
`manual:<mode>` for an override), so a stale override cannot hide.

The mode also appears in `service-status`, `health-check`, the dashboard, and
`ops-review`. Discord: `/growatt_outage_days` with no mode shows the current mode; pick all-days / weekdays-only to change it.

Mode-changing commands use a local `state/mode_command.lock` file to avoid overlapping Growatt writes.

## Inverter Not Reporting

When the inverter loses its connection to Growatt, the cloud keeps serving the last
snapshot rather than reporting an outage, so SOC and output mode stay plausible while
being hours old. The payload's `lost` flag is the signal; the timestamps beside it mix
the plant's timezone with the server's and must not be compared to each other.

While `lost` is set, `preserve-battery`, `return-sbu`, `watchdog-sbu` and
`auto-topup-check` refuse to run, `battery-alert` stops reasoning about the frozen SOC,
and `health-check` reports `[WARN] Inverter reporting`. It is a warning rather than a
failure so that an outage cannot block deployments.

The dashboard refresh loop reads status every 5 minutes, so it is usually the first to
notice the outage and to spot recovery. `battery-alert` and the mode-changing commands
feed the same state machine, tracked in `state/device_lost.json`. Discord gets one alert
when the inverter goes quiet — including the last-known SOC, labelled stale — and one when
it comes back. If the inverter stays silent, the alert repeats hourly (`DEVICE_LOST_REALERT_MINUTES`)
so a long outage cannot look like a single alert that was already handled.

Nothing needs clearing by hand — the state file is removed on the first reading that
shows the inverter reporting again.

## Growatt Account Lockout (507)

Growatt locks an account for ~24h after too many logins in a short window. The
login response looks like:

```text
Growatt login failed: {'msg': '507', 'lockDuration': '24', 'success': False,
'error': 'Current account has been locked for 24 hours'}
```

The lock is a **rolling window** — every fresh login attempt can reset the 24h
timer, so continuing to hit the API keeps the account locked indefinitely.

**Automatic protection.** On a 507, `connect()` writes a cooldown file
(`state/growatt_login_cooldown.json`) for `lockDuration` + 15 min and then
*refuses to attempt any login* until it expires, so scheduled jobs stop hammering
the account. A successful login clears it. `health-check` reports an active
cooldown as a WARN ("backing off until X"). Discord is not spammed (the
cloud-failure `alerted` flag de-dups).

**If you see this alert:**

1. Deploy the latest code if the cooldown logic isn't running yet (see *Diagnostics → update_server.sh*). Once deployed, the next failed login arms the cooldown and the hammering stops on its own.
2. Leave the account alone — do not repeatedly open ShinePhone/web to "test" it; each manual login can also reset the timer.
3. The cooldown auto-expires; the next scheduled job then logs in normally.

**If you confirm via ShinePhone that the account unlocked early:**

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py clear-login-cooldown
```

**Prevent recurrence — enable session reuse** (see *Important Config* below). It
caches the logged-in session and skips the rate-limited login endpoint on most
runs, which is what tripped the lock.

## Change Schedule

Edit `schedule.json`, then validate and reinstall:

```bash
cd ~/automation
nano schedule.json
.venv/bin/python growatt_power_guard.py validate-schedule
./install_cloud_cron.sh --dry-run
./install_cloud_cron.sh
```

Optional for manual shells: `.venv/bin/python -m pip install -e .` installs the
`growatt-guard` console script. Cron and service examples continue to use
`growatt_power_guard.py` for backwards compatibility. Run `./verify_local.sh`
before pushing local changes; it performs compile, quiet tests, schedule
validation, shell syntax, whitespace checks, and the public hygiene check. You
can also run `.venv/bin/python growatt_power_guard.py public-hygiene` by itself
before publishing docs or examples.

For temporary date changes, copy and edit the ignored override file:

```bash
cd ~/automation
cp schedule_overrides.example.json schedule_overrides.json
nano schedule_overrides.json
.venv/bin/python growatt_power_guard.py validate-schedule
./install_cloud_cron.sh --dry-run
./install_cloud_cron.sh
```

## Verify Cron

```bash
crontab -l | grep growatt-power-guard
```

Expected jobs:

```text
10 6 * * *
30 6 * * *
55 7 * * *
1 8 * * *
30 12 * * *
30 13 * * *
0 14 * * *
30 14 * * *
25 15 * * *
31 15 * * *
0 21 * * *
*/30 * * * *
*/20 18-23,0-5 * * *
* * * * *
10 21 * * 0
10 0 * * *
```

## Logs

```bash
tail -n 120 ~/automation/logs/growatt_power_guard.log
tail -n 120 ~/automation/logs/cron.log
tail -n 40 ~/automation/logs/mode_decisions.csv
```

growatt_power_guard.log rotates automatically by size. Install cron.log rotation on Linux with:

```bash
cd ~/automation
sudo ./install_logrotate.sh
```

Success response:

```text
{'msg': 'inv_set_success', 'success': True}
```

## Pause Or Reinstall

Pause the cloud schedule:

```bash
crontab -l | grep -v growatt-power-guard | crontab -
```

Reinstall the current schedule:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py validate-schedule
./install_cloud_cron.sh
```

## Important Config

```text
GROWATT_PLANT_ID=your_plant_id
GROWATT_DEVICE_SN=your_device_sn
LOW_BATTERY_SOC=50
EMERGENCY_SOC=30
EMERGENCY_SOC_RECOVERY=35
GROWATT_CLOUD_FAILURE_ALERT_THRESHOLD=3
DASHBOARD_STALE_MINUTES=30
GROWATT_MODE_DRIVER=spf5000

# Preserve-battery retries for transient Growatt mode-write failures
PRESERVE_UTILITY_MAX_ATTEMPTS=2
PRESERVE_UTILITY_RETRY_DELAY_SECONDS=30

# Session reuse: cache the Growatt session and reuse it until shortly before the
# configured TTL (0 = disabled, log in every run). Reduces logins from ~250/day
# to a handful and is the main defence against the 24h account lock (507).
# Growatt sessions have been observed expiring around 60 minutes, so 60 refreshes
# proactively at about 55 minutes.
# Enable after the account is healthy, then confirm the log shows
# "Reusing cached Growatt session" between logins. Concurrent stale-cache refreshes
# are coordinated through a local refresh lock so only one process logs in fresh.
# Set back to 0 to disable.
GROWATT_SESSION_TTL_MINUTES=60
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
DISCORD_BOT_TOKEN=your_bot_token
DISCORD_CONTROL_CHANNEL_ID=your_private_channel_id
DISCORD_CONTROL_ALLOWED_USER_IDS=your_discord_user_id
DISCORD_CONTROL_GUILD_ID=your_server_id
WEATHER_ENABLED=true
WEATHER_LAT=your_latitude
WEATHER_LON=your_longitude

# Battery capacity (required for runtime estimates, topup, and alerts)
BATTERY_CAPACITY_WH=30000
BATTERY_BMS_CUTOFF_SOC=25
BATTERY_CHARGE_RATE_W=3000

# Charge ceiling: hold off SBU repair until SOC reaches this level (0 = disabled)
BATTERY_CHARGE_TARGET_SOC=0

# Optional morning preservation deferral. Leave disabled until ops-review has
# at least 3 comparable morning preservation outcomes.
MORNING_SOLAR_BRIDGE_ENABLED=false
MORNING_SOLAR_BRIDGE_SAFETY_FLOOR_SOC=35
MORNING_SOLAR_BRIDGE_START_HOUR=6
MORNING_SOLAR_BRIDGE_RECOVERY_HOUR=10
MORNING_SOLAR_BRIDGE_LOAD_FACTOR=1.25

# Auto-topup: charge at night when battery won't last until sunrise (requires weather)
AUTO_TOPUP_ENABLED=false
AUTO_TOPUP_MIN_HOURS_TO_SUNRISE=4    # begin floor-only late safety checks within N hours (0 = disabled)
AUTO_TOPUP_MIN_MINUTES=0             # skip calculated topups shorter than N minutes (0 = disabled)
AUTO_TOPUP_TARGET_SOC=0              # optional reserve SOC at sunrise
AUTO_TOPUP_SUNRISE_FLOOR_SOC=35      # minimum projected SOC for late safety topups
AUTO_TOPUP_SOLAR_SKIP_KWH_M2=0       # sunny forecast skip threshold (0 = disabled)
AUTO_TOPUP_SOLAR_SKIP_MIN_MARGIN_MINUTES=60

# Low runtime alert: Discord alert when estimated runtime drops below this (0 = disabled)
RUNTIME_ALERT_MINUTES=0
RUNTIME_ALERT_CLEAR_MINUTES=0
```

If SOC is at or below `BATTERY_BMS_CUTOFF_SOC` and Growatt does not report grid bypass or AC charging, `battery-alert` escalates to "Low battery and utility not detected". Treat that as an immediate utility-input/breaker/charger check, because the expected low-SOC transfer/charging did not appear.

## Diagnostics

Run a read-only health check:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py health-check
.venv/bin/python growatt_power_guard.py health-check --notify
.venv/bin/python growatt_power_guard.py ops-review --days 7
.venv/bin/python growatt_power_guard.py battery-alert
.venv/bin/python growatt_power_guard.py weekly-summary
.venv/bin/python growatt_power_guard.py dashboard
.venv/bin/python growatt_power_guard.py dashboard-refresh --once
.venv/bin/python growatt_power_guard.py observability-refresh
.venv/bin/python growatt_power_guard.py dashboard-stale-alert
.venv/bin/python growatt_power_guard.py service-status
.venv/bin/python growatt_power_guard.py service-status --json
.venv/bin/python growatt_power_guard.py deployment-preflight
.venv/bin/python growatt_power_guard.py deployment-preflight --json
.venv/bin/python growatt_power_guard.py diagnostic-bundle
.venv/bin/python growatt_power_guard.py diagnostic-bundle --include-cloud
.venv/bin/python growatt_power_guard.py pv-metric-probe
.venv/bin/python growatt_power_guard.py schedule-preview --days 14 --json
.venv/bin/python growatt_power_guard.py schedule-calendar --days 14 --output growatt-schedule.ics
```

`health-check` reports readiness plus the next scheduled jobs. `service-status` is read-only and includes schedule lint, cron checks, dashboard
and PVOutput freshness, local pause/topup/lock state, and systemd active/enabled
restart detail where systemd is available.

Update the VPS from GitHub, reinstall cron, and run health check:

```bash
cd ~/automation
./update_server.sh
```

The checkout controls immutable packaged runtimes under `.deploy/releases/`.
Each update installs `requirements.lock`, verifies the source, builds and
validates a wheel, then atomically switches `.deploy/current`. Operational data
remains in the checkout and the three newest releases are retained. Validation
or post-activation failures restore the previous checkout and runtime. If
rollback itself fails, stop and recover the repository manually before
restarting services.

`update_server.sh` runs `deployment-preflight` and prints a preflight summary before pulling code. If an
auto-topup or Utility hold is active, the script refuses to continue until the
hold completes or is cancelled, to avoid interrupting return-to-SBU automation
during deploys.

To wait up to two hours for the hold to clear naturally, without cancelling it
or issuing any inverter command, run:

```bash
./update_server.sh --wait-for-clear 120
```

### Restricted CI deployment entrypoint

Production CI should call the root-owned deployment entrypoint instead of
sending an arbitrary shell command over SSH. Install the reviewed repository
version before updating the workflow or deployment account:

```bash
sudo install -o root -g root -m 0755 \
  deploy/growatt-deploy.sh /usr/local/bin/growatt-deploy
```

The entrypoint accepts only one lowercase 40-character commit SHA, fetches
`origin/main`, verifies that the requested SHA is the current verified main
commit, and then invokes `update_server.sh` with the normal safe-window wait
and the expected SHA. The deployment controller verifies the checked-out
commit again after its own pull and rolls back if `main` advanced in between.
Keep the existing deployment identity available until a deployment through the
entrypoint has completed and production health checks pass.

When migrating to a dedicated SSH identity, configure its authorized key with
OpenSSH `restrict` and a forced command that validates the original request,
sets the fixed production checkout path, and invokes this root-owned
entrypoint as the runtime owner. Do not grant the deployment account a general
shell, Docker-group membership, or unrestricted sudo.

If Discord reports `Schedule job ... has unsupported command` after an update, the VPS is running a stale Python process or mismatched files. Run:

```bash
cd ~/automation
git pull --ff-only
.venv/bin/python growatt_power_guard.py --help | grep auto-topup-check
.venv/bin/python growatt_power_guard.py validate-schedule
sudo systemctl restart growatt-dashboard-refresh.service growatt-dashboard-server.service growatt-dashboard-stale-alert.timer
./install_cloud_cron.sh
```

If the failure message still says `dashboard-refresh`, check for an old background loop and stop it:

```bash
pgrep -af "growatt_power_guard.py"
pkill -f "growatt_power_guard.py dashboard-refresh"
sudo systemctl restart growatt-dashboard-refresh.service
```

Install safe dashboard services:

```bash
cd ~/automation
./install_dashboard_service.sh
```

View from your laptop:

```bash
ssh -L 8080:localhost:8080 ubuntu@YOUR_VPS_IP
```

Open:

```text
http://localhost:8080/dashboard.html
```

The server serves a static file. Growatt is only called by the refresh service every 15 minutes by default (override with `DASHBOARD_REFRESH_MINUTES`).
That refresh service uses one Growatt read for both `dashboard.html` and PVOutput uploads when PVOutput is enabled.
The dashboard page shows a freshness badge, and `growatt-dashboard-stale-alert.timer` sends Discord alerts when `dashboard.html` is older than `DASHBOARD_STALE_MINUTES`.
Each refresh also writes `dashboard.json` with live metrics, metric source paths,
schedule summary, next automation action, PVOutput state, data-quality status,
`quality.data.reconciliation` energy-balance status, same-time daily insights,
and tonight risk planner data
for monitors or future apps. The built-in dashboard server serves it at
`/dashboard.json` without making another Growatt API call. The public read-only
contract is the top-level `generated_at`, `metrics`, `sources`, `planner`,
`schedule`, `automation`, `pvoutput`, `quality`, `history`, `assistant`, and
`freshness` objects. `freshness.last_successful_growatt_read_at` is the
latest dashboard source read, and `freshness.last_successful_pvoutput_upload_at`
is copied from the last successful PVOutput upload state when available.

```text
DASHBOARD_STALE_MINUTES=30
```

If a separate 10-minute `pvoutput-upload` cron job exists, remove it after installing the dashboard service. `observability-refresh` replaces that duplicate poller.

For a one-time historical generation import, first export the ShineServer
Energy view as CSV or configure an official `GROWATT_API_TOKEN`. Always run the
preview before applying:

```bash
.deploy/current/growatt-guard pvoutput-backfill --input /path/to/growatt-history.csv
.deploy/current/growatt-guard pvoutput-backfill --input /path/to/growatt-history.csv --apply
```

The preview report is written to `reports/pvoutput-backfill-preview.json` by
default. Check its `missing_days` and `conflicts` before the second command.
`--apply` is blocked while `DRY_RUN=true`; conflicts remain untouched unless
`--overwrite-conflicts` is also explicit. The command uploads completed daily
generation only and does not change inverter mode. A successful apply also
seeds the durable `history/daily_generation.jsonl` ledger, even if PVOutput
already contained every date. This is normally a one-time import: future days
are finalized automatically from late-evening observability samples. The
fallback uploader reserves eight hourly API requests for normal live uploads.

The ledger records load and Utility only from the day it started capturing them
(2026-11-12), and the Growatt app API has no per-day storage history. To fill
earlier days, log in to the Growatt website and, from that logged-in browser,
POST each month to `/panel/storage/getStorage6000EnergyMonthChart` with `date`
(`YYYY-MM`), `plantId` and `storageSn`. Save the `obj.charts` objects as
`{"YYYY-MM": charts, ...}` and import them, preview first:

```bash
.deploy/current/growatt-guard import-energy-history --input /path/to/energy-months.json
.deploy/current/growatt-guard import-energy-history --input /path/to/energy-months.json --apply
```

It fills `load_wh` and `utility_wh` only where a day has none, never changes
recorded values, reports solar disagreements, skips today, and copies the ledger
to `daily_generation.jsonl.bak-<timestamp>` before writing. Add `--correct-solar`
to also replace `generated_wh` on the reported days; the old value is kept in
`previous_wh`. PVOutput keeps its own copy, so correct it separately with
`pvoutput-backfill --overwrite-conflicts`.
It makes no Growatt calls; the website login stays manual so automation never
adds logins to the account.

Two durable ledgers sit beside it, both seeded automatically from the retained
metric history and both included in `backup-state`:

| File | Contents | Written by |
|---|---|---|
| `history/daily_generation.jsonl` | one finalized PV total per completed day, plus load, Utility, charge and discharge where recorded | observability refresh, `pvoutput-backfill`, `import-energy-history` |
| `history/bypass_daily.jsonl` | episodes, samples, minutes, and at-full grid kWh per completed day | observability refresh |

`solar-reconcile` runs nightly at 00:20 and reconciles the last seven finalized
days with PVOutput, repairing gaps and drift while posting a Discord summary of
what changed. Review its output before assuming a ledger value is authoritative
when PVOutput is disabled: without PVOutput the command reports that there is
nothing to reconcile.

## Local Application Health Watchdog

Configure `APP_HEALTH_TARGETS` with loopback `/health` endpoints and their
allowlisted Docker container names, then install the timer:

```bash
cd ~/automation
./install_app_health_monitor_service.sh
systemctl status growatt-app-health-monitor.timer
.deploy/current/growatt-guard app-health-monitor
```

Automatic recovery requires the service user to belong to the Docker group.
Without that access, monitoring continues and the restart denial is included in
the incident alert.

The default policy alerts after three consecutive failures and permits one
Docker restart per incident, with a 60-minute cooldown across incidents. Review
`state/app_health_monitor.json` and the service journal when an incident remains
active:

```bash
journalctl -u growatt-app-health-monitor.service --since today
```

Include ChainSum's readiness endpoint in the allowlisted targets:

```text
ChainSum|http://127.0.0.1:5083/health/ready|chainsum-app-1|app.example.invalid
```

Replace the example Host header with ChainSum's configured public host. The
request itself remains restricted to the loopback URL.

## Encrypted Growatt Recovery Backups

The scheduled recovery backup is deliberately selective: durable operational
history, calibration evidence, the mode audit, and schedule overrides are
included; credentials, session state, notifications, command locks, and active
Utility ownership are excluded.

Install the service, create `/etc/growatt-guard/backup.env` from
`deploy/backup.env.example` with root ownership and mode `0600`, then prove a
manual run before enabling the timer:

```bash
cd ~/automation
./install_growatt_backup_service.sh
sudo systemctl start growatt-backup.service
sudo journalctl -u growatt-backup.service -n 50 --no-pager
sudo systemctl enable --now growatt-backup.timer
systemctl list-timers growatt-backup.timer --no-pager
```

A successful job means the JSON recovery set was encrypted, decrypted into a
temporary location, restored through the application's validation path without
network access, and accepted by B2. The upload contains ciphertext only. Local
encrypted artifacts default to 14-day retention.

Periodically rehearse recovery into a brand-new scratch directory and delete
that plaintext scratch data when review is complete:

```bash
sudo growatt-restore-backup \
  /opt/growatt-guard/backups/growatt-YYYYMMDDTHHMMSSZ.backup.json.gpg \
  /tmp/growatt-restore-rehearsal
```

## Discord Control Bot

The control bot is optional and separate from the send-only Discord webhook. It should only be invited to a private control channel and allowlisted to your Discord user ID.

Available slash commands: `/growatt_status`, `/growatt_health`, `/growatt_dashboard`, `/growatt_refresh`, `/growatt_pause`, `/growatt_resume`, `/growatt_outage_days`, `/growatt_sbu`, `/growatt_utility`, `/growatt_preserve`, `/growatt_topup`, `/growatt_topup_cancel`.

`/growatt_dashboard` shows live SOC, output mode, battery power, load, and PVOutput at a glance without running a full status command in the channel.

Install or restart it:

```bash
cd ~/automation
.venv/bin/python -m pip install -r requirements.txt
./install_discord_bot_service.sh
```

Check status and logs:

```bash
sudo systemctl status growatt-discord-control.service
journalctl -u growatt-discord-control.service -n 80 --no-pager
```

Emergency stop for all Discord write controls:

```bash
sudo systemctl stop growatt-discord-control.service
```

Expose on a dashboard subdomain:

```bash
cd ~/automation
./install_dashboard_service.sh
DASHBOARD_DOMAIN=dashboard.example.com DASHBOARD_EMAIL=you@example.com ./install_dashboard_proxy.sh
```

Keep basic auth enabled for normal internet-facing deployments. The dashboard is read-only, but it exposes SOC, output mode, load/grid/PV power, schedule timing, freshness timestamps, PVOutput state, and recent local history through both `dashboard.html` and `/dashboard.json`. Disable auth only for a deliberate public status page.

To expose it without basic auth:

```bash
DASHBOARD_AUTH_ENABLED=false DASHBOARD_DOMAIN=dashboard.example.com DASHBOARD_EMAIL=you@example.com ./install_dashboard_proxy.sh
```

Before running the proxy installer, create an `A` record for the dashboard subdomain pointing to the VPS public IP and open ports `80` and `443`.

Growatt cloud flakiness alerts:

```text
GROWATT_CLOUD_FAILURE_ALERT_THRESHOLD=3
```

Discord alerts after 3 consecutive Growatt cloud login/status failures, then sends a recovery message when cloud reads work again.

## Weather Thresholds

Weather-aware thresholds are conservative:

```text
rainy/cloudy -> 50%
normal       -> 45%
sunny        -> 40%
```

Check the current threshold:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py weather-threshold
```

## Discord Alerts

The automation can post to Discord on successful mode switches, health reports, emergency battery alerts, daily/weekly/monthly summaries, repeated Growatt cloud failures, recoveries, and other failures. All notifications use rich embeds with colour-coded severity.

```text
DISCORD_NOTIFY_SUCCESS=true
DISCORD_NOTIFY_SKIP=false
DISCORD_NOTIFY_FAILURE=true
```

Test after changing the webhook:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py test-discord
```

If Discord returns `HTTP 403: Forbidden`, regenerate the webhook and replace `DISCORD_WEBHOOK_URL` in `.env` with the fresh full URL.
