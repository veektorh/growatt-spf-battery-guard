# Growatt SPF Battery Preservation Guard

[![CI](https://github.com/veektorh/growatt-spf-battery-guard/actions/workflows/ci.yml/badge.svg)](https://github.com/veektorh/growatt-spf-battery-guard/actions/workflows/ci.yml)

This automates battery-preservation mode switching for a Growatt SPF 6000 ES on ShinePhone. It runs year-round with season-aware thresholds:

- `preserve-battery` runs before known outage windows and switches to Utility when SOC is below threshold.
- `return-sbu` runs a few minutes before each outage and switches back to SBU priority.
- `health-check --notify` reports VPS/cron/Growatt readiness before the day starts.
- `battery-alert` sends a throttled Discord warning if SOC drops below `EMERGENCY_SOC`.
- `runtime-alert` sends a Discord warning when estimated battery runtime drops below a configured threshold.
- `watchdog-sbu` repairs a missed SBU switch; with `BATTERY_CHARGE_TARGET_SOC` set it waits until charging is complete before repairing.
- `auto-topup-check` fires a timed Utility top-up at night when the battery won't survive until sunrise; `topup-complete-check` resumes automation once it finishes and reports the implied AC charge rate so you can tune `BATTERY_CHARGE_RATE_W` over time.
- Weather-aware thresholds reduce utility use on good solar days.
- Season profiles automatically lower thresholds in the dry season (November–March) when solar is stronger.

The script starts in `DRY_RUN=true` mode. In dry-run it logs in and prepares the command, but does not change the inverter.

## Developer Docs

- [AGENTS.md](AGENTS.md) gives coding agents the safety rules, module map, and verification checklist.
- [ARCHITECTURE.md](ARCHITECTURE.md) explains the command flow and module boundaries.
- [ROADMAP.md](ROADMAP.md) lists improvement and enhancement ideas for future work.
- [RUNBOOK.md](RUNBOOK.md) covers VPS operations and recovery steps.
- [PUBLIC_RELEASE_CHECKLIST.md](PUBLIC_RELEASE_CHECKLIST.md) lists public-repo hygiene checks.

## Setup

```bash
cd ~/automation
python3 -m pip install -r requirements.txt
cp .env.example .env
${EDITOR:-nano} .env
```

Optional: install the package in editable mode to get the `growatt-guard`
console script. The existing `growatt_power_guard.py` entry point remains the
compatibility path used by the cron/service examples.

```bash
python3 -m pip install -e .
growatt-guard validate-schedule
```

Before committing local changes on Linux/macOS, run the offline verification
helper:

```bash
./verify_local.sh
.venv/bin/python growatt_power_guard.py public-hygiene
```

Fill in:

```text
GROWATT_USERNAME=...
GROWATT_PASSWORD=...
LOW_BATTERY_SOC=50
EMERGENCY_SOC=30
DRY_RUN=true
```

Then test reading data:

```bash
.venv/bin/python growatt_power_guard.py status
.venv/bin/python growatt_power_guard.py probe
```

`probe` writes a redacted JSON file under `logs/`. Use this once so we can confirm the exact SPF setting command for your account/firmware before turning `DRY_RUN=false`.

For this inverter, the probe selected:

```text
GROWATT_PLANT_ID=your_plant_id
GROWATT_DEVICE_SN=your_device_sn
```

You can add those to `.env` so future runs do not rely on auto-selecting the first plant/device.

## Mode switching

Your SPF 6000 ES PLUS uses Growatt's SPF5000 storage setting command:

```text
GROWATT_MODE_DRIVER=spf5000
```

`preserve-battery` retries transient Utility-switch failures twice by default (`PRESERVE_UTILITY_MAX_ATTEMPTS=2`, `PRESERVE_UTILITY_RETRY_DELAY_SECONDS=30`).

After a mode write, the guard re-reads `outputConfig` with a short delay and a few retries (`MODE_VERIFY_DELAY_SECONDS=5`, `MODE_VERIFY_ATTEMPTS=4`, `MODE_VERIFY_RETRY_DELAY_SECONDS=10`) so stale Growatt cloud status does not raise a false "Switch not confirmed" alert.

The script sends `storage_spf5000_ac_output_source` through Growatt's `storageSPF5000Set` action on `tcpSet.do`:

```text
0 = SBU priority
2 = Utility first
```

Keep `DRY_RUN=true` for the first `preserve-battery` and `return-sbu` manual test. After the dry-run output looks right, set `DRY_RUN=false`.

## Weather-Aware Threshold

Weather support is optional and uses [Open-Meteo](https://open-meteo.com/en/docs), which does not require an API key. The forecast checks hourly precipitation and cloud cover for the next few hours.

This setup keeps your rainy-season threshold at `50%`, then reduces utility use on better solar days:

```text
rainy/cloudy -> 50%
normal       -> 45%
sunny        -> 40%
```

Enable it in `.env`:

```text
WEATHER_ENABLED=true
WEATHER_LAT=your_latitude
WEATHER_LON=your_longitude
WEATHER_TIMEZONE=Africa/Lagos
LOW_BATTERY_SOC=50
LOW_BATTERY_SOC_NORMAL=45
LOW_BATTERY_SOC_SUNNY=40
```

The dashboard's `Tomorrow PV` kWh estimate uses the same Open-Meteo forecast,
but it also needs your array size so it can convert irradiance into generation:

```text
PANEL_KWP=your_array_kwp
PANEL_PERFORMANCE_RATIO=0.75
```

### Season Profiles

Enable season profiles to automatically lower thresholds during the dry season (November–March for Lagos), when solar irradiance is higher and the battery tops up faster:

```text
SEASON_PROFILES_ENABLED=true
```

When enabled, the dry-season thresholds are:

```text
rainy/cloudy -> 45%
normal       -> 35%
sunny        -> 35%
```

The rainy season (April–October) uses the `LOW_BATTERY_SOC` / `LOW_BATTERY_SOC_NORMAL` / `LOW_BATTERY_SOC_SUNNY` values from `.env` unchanged. Season adjustment is applied on top of the weather-aware threshold at run time, so no schedule changes are needed.

Test the current dynamic threshold:

```bash
python growatt_power_guard.py weather-threshold
```

### Morning Solar Bridge

`ops-review` evaluates morning preservation holds against the observed PV,
load, SOC, and grid-import timeline through the configured recovery hour. It
reports whether the no-Utility counterfactual would likely have recovered the
preserve target, crossed the safety floor, or lacks complete evidence. At least
three complete post-change shadow decisions where the bridge forecast was
eligible are required before it recommends reviewing a bridge trial. Older
holds remain visible but cannot validate a forecast that was not recorded.

The active bridge is opt-in and disabled by default:

```text
MORNING_SOLAR_BRIDGE_ENABLED=false
MORNING_SOLAR_BRIDGE_SAFETY_FLOOR_SOC=35
MORNING_SOLAR_BRIDGE_START_HOUR=6
MORNING_SOLAR_BRIDGE_RECOVERY_HOUR=10
MORNING_SOLAR_BRIDGE_LOAD_FACTOR=1.25
```

When enabled, `preserve-battery` defers Utility only inside the configured
start/recovery window and if the complete hourly
irradiance forecast projects recovery to the weather-adjusted preserve target
without crossing the effective safety floor. Current load is held flat and
uplifted by `MORNING_SOLAR_BRIDGE_LOAD_FACTOR`. Missing forecast intervals,
capacity, array size, load, or any unsafe projection retain the existing
Utility behavior. Rainy/cloudy irradiance is discounted by the existing learned
forecast-calibration factor (or its conservative default). Configure
`BATTERY_CAPACITY_WH`, `PANEL_KWP`, and weather
inputs first, and keep the bridge disabled until the preservation scorecard has
enough comparable evidence. Runtime enforces the same gate: setting the flag
early cannot defer Utility until at least three complete outcomes produce the
`review-solar-bridge` recommendation.

## Battery Capacity & Runtime

Set your battery specs so the automation can estimate runtime, time topups accurately, and send low-runtime alerts:

```text
BATTERY_CAPACITY_WH=30000
BATTERY_BMS_CUTOFF_SOC=25
BATTERY_CHARGE_RATE_W=3000
```

`BATTERY_CAPACITY_WH` is the total nameplate capacity (e.g. 2 × 15 kWh = 30 000 Wh).
`BATTERY_BMS_CUTOFF_SOC` is the SOC at which the BMS cuts off — runtime and topup estimates use this as the floor.
`BATTERY_CHARGE_RATE_W` is the AC charger output. Required for topup duration estimates and auto-topup.

To measure the actual charge rate from your inverter:

```bash
.venv/bin/python growatt_power_guard.py estimate-charge-rate --wait-seconds 900
```

Run this while on Utility (charging). The command reads SOC before and after the wait and prints an estimate.

You can also let auto-topup measure it passively: each time `topup-complete-check` completes a topup it compares starting and ending SOC to back-calculate the implied rate and prints it. If the implied rate differs from `BATTERY_CHARGE_RATE_W` by 10% or more, the output suggests an updated value and a Discord embed is sent.

Auto-topup also plans with that measured rate. Once at least five completed top-ups have been recorded and their average is slower than `BATTERY_CHARGE_RATE_W`, `auto-topup-check` sizes the next top-up with the average instead, so a top-up is not cut short by an optimistic rating. It never plans faster than `BATTERY_CHARGE_RATE_W` and never below half of it. The audit note records the rate used as `planned_charge_rate_w`.

A top-up that reaches its time limit within one SOC point of its target is recorded as `topup-target-reached`, because targets are fractional while the inverter reports SOC in whole points.

### Charge Ceiling

To stop `watchdog-sbu` from returning to SBU while the battery is still charging toward a useful level, set a target SOC:

```text
BATTERY_CHARGE_TARGET_SOC=75
```

`watchdog-sbu` will hold on Utility until SOC reaches 75%, then repair to SBU normally. Set to `0` to disable.

Automatic Utility-to-SBU transitions also have a low-SOC safety guard. The
default `MIN_SBU_RETURN_SOC=30` blocks `return-sbu` and watchdog repairs when
SOC is below 30%, or when SOC cannot be read, leaving the Utility hold in place
for retry. For an exceptional outage, a manual operator can bypass the guard
with an audited reason:

```bash
python growatt_power_guard.py return-sbu --allow-low-soc --reason "utility outage expected"
```

Set `MIN_SBU_RETURN_SOC=0` only if you deliberately want to disable the guard.
The guard state, latest blocked/bypassed event, active blocked hold, and forecast
calibration readiness are also shown by `health-check`, `service-status`,
`deployment-preflight`, the dashboard, and `dashboard.json`.

### Auto-Topup at Night

Enable auto-topup to automatically charge from Utility at night when the battery won't survive until sunrise:

```text
AUTO_TOPUP_ENABLED=true
AUTO_TOPUP_MIN_HOURS_TO_SUNRISE=4
AUTO_TOPUP_MIN_MINUTES=0
AUTO_TOPUP_MAX_MINUTES=0
AUTO_TOPUP_TARGET_SOC=0
AUTO_TOPUP_SUNRISE_FLOOR_SOC=35
AUTO_TOPUP_SOLAR_SKIP_KWH_M2=0
AUTO_TOPUP_SOLAR_SKIP_MIN_MARGIN_MINUTES=60
```

Requires `BATTERY_CAPACITY_WH`, `BATTERY_CHARGE_RATE_W`, `WEATHER_LAT`, and `WEATHER_LON`.

`AUTO_TOPUP_MIN_HOURS_TO_SUNRISE` marks the late safety window. Inside it, topups run only when projected sunrise SOC would fall below `AUTO_TOPUP_SUNRISE_FLOOR_SOC`; checks stop entirely inside the final hour before sunrise. Set to `0` to disable late safety behavior. The `estate-24h` profile sets `late_safety` to false, so that window does not start a charge on it. The evening reserve top-up still runs.

`AUTO_TOPUP_MIN_MINUTES` skips tiny topups, including during the late safety window: if the calculated charge duration is below this value, the inverter stays in SBU and the next scheduled check reevaluates the deficit. Set to `0` to allow any positive topup duration.

`AUTO_TOPUP_MAX_MINUTES` bounds a scheduled topup window. Leave it at `0`: the window is then sized by the sunrise horizon maths, and the recorded completion target is what that window can actually deliver, so a topup finishes instead of expiring a few points short and starting a second one. Set it only to cap grid use deliberately; when it binds, the completion target is lowered to the reachable SOC and the next check plans the remainder. `DISCORD_TOPUP_MAX_MINUTES` caps a manual `/growatt_topup` request and does not affect the schedule.

`AUTO_TOPUP_TARGET_SOC` is an optional reserve target for sunrise. `AUTO_TOPUP_SOLAR_SKIP_KWH_M2` may skip only optional reserve topups on sunny forecasts; it will not skip topups needed to reach sunrise plus `AUTO_TOPUP_SOLAR_SKIP_MIN_MARGIN_MINUTES`.

Auto-topup pause and start notifications include the computed topup target SOC so you can see the stop target, not just the duration.

The bundled schedule uses 20-minute start checks and an all-day one-minute completion safety net:

```text
*/20 18-23,0-5 * * *  auto-topup-check      # starts a topup if needed, exits immediately
* * * * *             topup-complete-check  # resumes automation once the topup window expires
```

`auto-topup-check` is non-blocking: it evaluates whether a topup is needed, starts one if so (pausing automation, switching to Utility, writing state), and exits in seconds. `topup-complete-check` detects when the window has elapsed, resumes automation, and calls `return-sbu`.

Checks begin at 18:00 so a needed overnight reserve can be built while estate
Utility is still available. Starting the checks does not force a topup:
adequately charged batteries remain in SBU.

Overnight-load learning keeps one averaged sample per night. It uses separate weekday/weekend averages after at least three matching nights; until then it falls back to the broader recent average. `topup-status` reports an active hold's SOC gain, configured/learned/observed charge rates, revised completion estimate, and stalled-charging warnings:

```bash
.venv/bin/python growatt_power_guard.py topup-status
.venv/bin/python growatt_power_guard.py topup-status --json
```

The Discord control bot also accepts `/growatt_topup_cancel` to abort a running topup early.

### Observed Supply

Each dashboard snapshot records the inverter's grid (AC input) voltage, which
reads about 0 V while the estate supply is cut. `supply-history` lists when the
supply actually went off and came back, set against the active profile's
scheduled outage windows, with the SOC on either side of each cut start. Edges
are shown as the pair of snapshots that bracket them, so their precision is the
dashboard refresh interval. It reads local history only and makes no Growatt
call. The dashboard shows the current state in the Now tab strip (Estate
Supply) and the last week as the Observed Supply table on the Automation tab:

```bash
.venv/bin/python growatt_power_guard.py supply-history --days 3
.venv/bin/python growatt_power_guard.py supply-history --json
```

### Morning Watch

`morning-watch` checks the previous night and that morning against the open
roadmap watch conditions, using only the mode decision audit and the dashboard
snapshot history. It makes no Growatt call and changes no inverter mode. It
reports:

- a top-up completion deferred inside a preserve window (N5);
- two or more preserve holds before the morning cut (N29);
- a morning cut that started below the threshold the last pre-cut job used
  (N30), and on a sunny-threshold morning PV below load for 30 minutes or more
  during that cut (N31);
- sunrise SOC more than 3 points under the night plan's sunrise target when the
  plan was not clamped to a full battery;
- an SBU return or watchdog skipped by the command lock with no SBU
  confirmation within 15 minutes.

The 12:20 cron job runs it with `--notify`, which posts one Discord embed when
something fired, stays silent on a clean morning, and posts at most once per
day:

```bash
.venv/bin/python growatt_power_guard.py morning-watch                    # today, print only
.venv/bin/python growatt_power_guard.py morning-watch --date 2026-11-30 --json
```

### Prepaid Utility Units

The inverter reports only the grid energy it draws itself; a prepaid meter also
counts loads wired straight to the grid. `utility-units` keeps the meter's own
numbers so the estate's real consumption can be measured instead of estimated.
One unit is one kWh. Record the balance whenever you check the meter and each
purchase:

```bash
.venv/bin/python growatt_power_guard.py utility-units reading 280
.venv/bin/python growatt_power_guard.py utility-units topup 100 --cost 15000
.venv/bin/python growatt_power_guard.py utility-units report
.venv/bin/python growatt_power_guard.py utility-units report --month 2026-11 --json
.venv/bin/python growatt_power_guard.py utility-units list
```

Purchases are top-ups, not consumption: a month where you buy 600 and carry 150
over is not a 600-unit month. Consumption between two readings is
`opening balance + top-ups - closing balance`, so a period needs a reading at
each end. The default period is the current month. The burn rate uses the last
14 days of readings, and days of cover divide the current balance by it.

The report also subtracts the daily ledger's inverter grid energy from the
meter's total, which splits consumption into inverter use and use outside the
inverter. Both rows carry their share of the meter units. A second line shows
the PV-versus-grid share of inverter supply over the same whole days, counting
only days that carry both PV and grid energy. The split counts only finalized
whole days strictly between the two readings, so boundary days are excluded and
a partial ledger is labelled rather than guessed. The dashboard's Energy tab
shows the same panel, and when the dashboard is served (`serve-dashboard`) its
form records a reading or a purchase directly; the panel refreshes in place
without a Growatt call.

The ledger is `history/utility_units.jsonl` under the data directory, included
in `backup-state` and `restore-state`. It is plain JSONL if an entry needs
correcting by hand; `utility-units delete <index>` removes the event shown at
that index by `utility-units list`.

`cost` on a top-up is the cash actually paid; the report shows it as paid and
as an effective price per unit. Tariffs are effective-dated, so a price change
is a new dated row and past months keep their own rate:

```bash
.venv/bin/python growatt_power_guard.py utility-units tariff --rate 200 --fixed 50000 --from 2026-11-01
.venv/bin/python growatt_power_guard.py utility-units tariff --rate 210 --fixed 50000 --from 2026-12-01
.venv/bin/python growatt_power_guard.py utility-units tariff --list
```

A period's cost is `units used x the rate effective on its closing reading`,
plus the monthly fixed charge pro-rated by the days the period covers in each
month (six December days carry 6/31 of December's charge). The
fixed charge is modelled as cash billed and is not deducted from the meter, so
it never enters the units, the burn rate or the inverter split. A rate change
inside a period is disclosed in the report rather than silently split.

The served dashboard carries the same tariff form behind the panel's Tariff
disclosure, including the effective date. A future-dated row is reported as the
next tariff until its date arrives, so an announced change can be entered at
once without altering the current month.

### Hourly Load Profile

`load-profile` is a shadow view of the house load by hour of day: for each hour,
the median of each day's mean `load_w` over the retained snapshot history (about
eight days), with the 20th-80th percentile as the likely range. An hour needs
three days. It also projects the 18:00-06:00 night from those hours and prints
it beside the band planner's learned evening and overnight rates. The planner
does not use it; see ROADMAP N17. The dashboard's Energy tab shows it as the
Load by Hour chart with the same night comparison underneath.

```bash
.venv/bin/python growatt_power_guard.py load-profile
.venv/bin/python growatt_power_guard.py load-profile --json
```

### Low Runtime Alert

Send a Discord alert when estimated battery runtime drops below a threshold:

```text
RUNTIME_ALERT_MINUTES=90
RUNTIME_ALERT_CLEAR_MINUTES=120
```

`RUNTIME_ALERT_MINUTES` triggers the alert. `RUNTIME_ALERT_CLEAR_MINUTES` clears it when runtime recovers (defaults to 1.5× the alert threshold if unset). State is tracked so the alert fires once and clears once, with no repeat spam.

### Grid Bypass Alert

`battery-alert` also detects actual grid bypass/AC charging from Growatt status text and live grid/charge power, independent of the configured output source. Set the SOC threshold for this warning:

```text
BYPASS_ALERT_SOC=40
```

When bypass is detected above that SOC, Discord gets up to three warnings for the active incident. The counter resets once bypass stops or SOC drops to/below the threshold. This is read-only; it does not change inverter mode.

When SOC is at or below `BATTERY_BMS_CUTOFF_SOC`, `battery-alert` also checks whether Growatt reports grid bypass or AC charging. If not, the Discord alert is escalated to "Low battery and utility not detected" with the live charge/grid/discharge evidence so you know the expected utility transfer/charging did not appear.

Add a cron job (e.g. every 15 min):

```text
*/15 * * * *   runtime-alert
```

## Discord Notifications

Discord notifications are optional. Create a webhook in your Discord server:

```text
Server Settings -> Integrations -> Webhooks -> New Webhook -> Copy Webhook URL
```

Then add it to `.env`:

```text
DISCORD_WEBHOOK_URL=https://discord.com/api/webhooks/...
DISCORD_NOTIFY_SUCCESS=true
DISCORD_NOTIFY_SKIP=false
DISCORD_NOTIFY_FAILURE=true
GROWATT_CLOUD_FAILURE_ALERT_THRESHOLD=3
```

Test it:

```bash
python growatt_power_guard.py test-discord
```

If the test returns `HTTP 403: Forbidden`, regenerate the webhook in Discord and paste the fresh full URL into `.env`. Make sure it starts with:

```text
https://discord.com/api/webhooks/
```

Notifications are sent when:

```text
preserve-battery switches to Utility first
return-sbu switches to SBU priority
watchdog-sbu repairs a missed SBU switch
auto-topup-check starts a night topup when battery won't reach sunrise
topup-complete-check resumes automation after topup, with SOC delta and implied charge rate
daily-summary posts the end-of-day summary
weekly-summary posts the weekly performance report
monthly-summary posts the previous calendar month's performance summary
solar-reconcile alerts and repairs when the daily solar ledger drifts from PVOutput
health-check --notify posts readiness diagnostics, including the next scheduled jobs
battery-alert detects or clears an emergency SOC episode
runtime-alert sends and clears a low-runtime warning
Growatt cloud failures alert after repeated consecutive failures
other command failures alert immediately, if DISCORD_NOTIFY_FAILURE=true
checks are skipped, only if DISCORD_NOTIFY_SKIP=true
```

All Discord notifications are sent as rich embeds with colour-coded severity.

## Discord Control Bot

The webhook above is send-only. To trigger safe write actions from Discord, run the optional private control bot.

Create a Discord application/bot, invite it to your server, then put it in a private control channel. In Discord, enable Developer Mode and copy:

```text
your Discord user ID
the private channel ID
the server/guild ID
the bot token
```

Add these to `.env`:

```text
DISCORD_BOT_TOKEN=your_bot_token
DISCORD_CONTROL_CHANNEL_ID=your_private_channel_id
DISCORD_CONTROL_ALLOWED_USER_IDS=your_discord_user_id
DISCORD_CONTROL_GUILD_ID=your_server_id
DISCORD_TOPUP_MAX_MINUTES=180
```

Install the bot service on the VPS:

```bash
cd ~/automation
.venv/bin/python -m pip install -r requirements.txt
./install_discord_bot_service.sh
```

Available slash commands:

```text
/growatt_status      — run the status command and show key metrics
/growatt_health      — run the health check and show results
/growatt_dashboard   — show live SOC, output mode, battery power, load, PVOutput at a glance
/growatt_refresh     — force an immediate dashboard refresh
/growatt_pause       — pause scheduled mode-changing automation
/growatt_resume      — resume automation after a pause
/growatt_outage_days — view or set which days the estate has power cuts (all or weekdays only)
/growatt_profile    — show the active estate schedule profile, or switch to another by name
/growatt_sbu         — manually switch to SBU priority
/growatt_utility     — manually switch to Utility first
/growatt_preserve    — run preserve-battery immediately
/growatt_topup        — charge from grid for N minutes (or to a target SOC), then return to SBU
/growatt_topup_status — show SOC, target, ownership, elapsed time, expiry, and projected completion
/growatt_topup_cancel — abort a running topup early and return to SBU
```

`/growatt_topup minutes:60` (or `target_soc:80`) persists ownership, pauses
scheduled mode-changing automation, switches to Utility, and exits immediately.
The all-day `topup-complete-check` job runs every minute and is local-only when
no hold exists, so a time-boxed top-up ends within a minute of its deadline
instead of waiting for the next schedule tick. It resumes automation and returns
to SBU when the time expires or the SOC target is reached, so Discord bot
restarts do not orphan completion. When a top-up ends inside the profile's
preserve window with SOC still under the preserve threshold, completion keeps
the owned Utility hold until the scheduled `return-sbu` instead of forcing SBU
and waiting for a preserve retry.
Top-up completion and cancellation clear local top-up state only after resume
succeeds, `return-sbu` exits successfully, and the canonical Utility ownership
file has been cleared. Failed, blocked, paused, or unverified SBU cleanup keeps
ownership state for a safe retry.

## Estate Profiles

`schedule.json` holds jobs shared by every estate regime plus named `profiles`.
Each profile declares the estate `outages` for display and the mode-changing
`jobs` (preserve, return-SBU, watchdog) that match those outage times. The
active profile is stored in `state/schedule_profile.json`, so switching does not
edit `schedule.json` and does not need a cron reinstall.

```json
{
  "timezone": "Africa/Lagos",
  "active_profile": "estate-19h",
  "jobs": [
    {"id": "daily-summary", "cron": "0 21 * * *", "command": "daily-summary"}
  ],
  "profiles": {
    "estate-19h": {
      "label": "19h weekday / 21.5h weekend",
      "description": "Weekday cuts and a weekend morning cut",
      "outages": [
        {"days": "weekdays", "start": "08:00", "end": "10:30"},
        {"days": "weekends", "start": "08:00", "end": "10:30"}
      ],
      "jobs": [
        {"id": "morning-preserve", "cron": "30 6 * * *", "command": "preserve-battery"}
      ]
    }
  }
}
```

Cron installs every profile's job variants as
`run-scheduled --profile <name> <job-id>`; `run-scheduled` exits immediately
when that profile is not active, so a switch applies on the next scheduled tick.
`--profile` is only passed by cron; manual `run-scheduled <job-id>` resolves
against the active profile.

| Key | Label | Weekday cuts | Weekend cuts | Afternoon mode jobs |
|---|---|---|---|---|
| `estate-19h` | 19h weekday / 21.5h weekend | 08:00-10:30, 15:30-18:00 | 08:00-10:30 (Sat and Sun) | weekday preserve 12:30/13:30/14:00/14:30, return 15:25, watchdog 15:31 |
| `estate-16h` | 16h weekday / 18h weekend | 08:00-12:00, 14:00-18:00 | 08:00-11:00, 15:00-18:00 | weekday preserve 12:05/12:35/13:15, return 13:55, watchdog 14:01; weekend preserve 11:05/12:35/14:15, return 14:55, watchdog 15:01 |
| `estate-18h` | 18h weekday / 20h weekend | 08:00-11:00, 15:00-18:00 | 08:00-11:00, 17:00-18:00 | weekday preserve 11:05/12:05/13:05/14:05, return 14:55, watchdog 15:01; weekend preserve 11:05/13:05/15:05/16:05, return 16:55, watchdog 17:01 |

All profiles share the 06:30/06:40 preserve, 07:55 return, and 08:01 watchdog
sequence; `estate-16h` and `estate-18h` add a 06:00 preserve so a low battery has
an extra hour to charge before the longer morning cut.

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py profiles
.venv/bin/python growatt_power_guard.py set-profile estate-16h --reason "estate notice"
.venv/bin/python growatt_power_guard.py schedule-preview --days 7
```

Discord: `/growatt_profile` with no `profile` shows the active profile and
available names; `/growatt_profile profile:estate-16h` switches.

The dashboard shows an **Estate Profile** card with the active label, its
outage windows, and one button per profile. Selecting a profile opens a
confirmation sheet listing the switch target's outage windows and every
preserve/return/watchdog job with its day and time; nothing changes until
**Confirm switch** is pressed. The POST goes to `/profile`, and the card
refreshes from `/api/profile` without waiting for the next observability
refresh. Keep the dashboard behind the basic-auth proxy: the toggle is a write
endpoint, and `serve-dashboard` binds to `127.0.0.1` by default.

The outage-day gate follows the active profile: `set-outage-days auto` skips
`preserve-battery` on days the profile declares no cuts. `estate-19h` has
weekend morning cuts only, so its weekday-only afternoon jobs are also scoped
by cron (`* * 1-5`) — the gate is per day, not per window. `return-sbu` and
`watchdog-sbu` are never gated — they cannot import grid
and are what closes a Utility hold. `set-outage-days all` / `weekdays` remain
manual overrides for ad-hoc cuts; `outage-status` names the authority in force.

For the full checklist when the estate publishes a new schedule, see
[RUNBOOK.md](RUNBOOK.md#adding-or-changing-an-estate-schedule).

### Current schedule (`estate-19h`)

Estate power is unavailable during these windows:

```text
Weekdays: 08:00-10:30 and 15:30-18:00
Weekends: 08:00-10:30 (Saturday and Sunday)
```

The automation should therefore:

```text
06:10 daily       post Discord health report
06:30 daily       preserve-battery if SOC is below 50%
06:40 daily       retry preserve-battery if the first Utility switch failed
07:55 daily       return to SBU before the 08:00 outage
08:01 daily       verify SBU and retry once if needed
12:30 weekdays    catch a battery that has not recovered by noon
13:30 weekdays    begin conditional afternoon battery preservation
14:00 weekdays    retry if SOC became low after the first check
14:30 weekdays    final preserve check before the afternoon outage
15:25 weekdays    return to SBU before the 15:30 outage
15:31 weekdays    verify SBU and retry once if needed
21:00 daily       post Discord daily summary
*/30 always       alert once if battery SOC drops below 30%
21:10 Sundays     post weekly performance summary
00:10 daily       prune old generated probe/temp files
00:20 monthly     prune audit CSV rows older than retention
```

The morning sequence runs every day because both day types have an 08:00 cut;
only the afternoon jobs are weekday-scoped, since weekends have no afternoon
cut to preserve against.

The cloud cron installer reads the shared jobs and every profile from
[schedule.json](schedule.json). Cron calls
`run-scheduled [--profile <name>] <job-id>`, which applies date overrides before
running the job. To change an outage window or a job time, edit `schedule.json`,
validate it, then reinstall cron:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py validate-schedule
./install_cloud_cron.sh --dry-run
./install_cloud_cron.sh
```

`set-outage-days` is the manual override for ad-hoc cuts and for legacy
schedules without profiles; `auto` is the profile-driven mode.

## Run manually

```bash
.venv/bin/python growatt_power_guard.py preserve-battery
.venv/bin/python growatt_power_guard.py force-utility --reason "manual top-up"
.venv/bin/python growatt_power_guard.py return-sbu
.venv/bin/python growatt_power_guard.py watchdog-sbu
.venv/bin/python growatt_power_guard.py daily-summary
.venv/bin/python growatt_power_guard.py weekly-summary
.venv/bin/python growatt_power_guard.py monthly-summary
.venv/bin/python growatt_power_guard.py rotate-logs
.venv/bin/python growatt_power_guard.py weather-threshold
.venv/bin/python growatt_power_guard.py validate-schedule
.venv/bin/python growatt_power_guard.py health-check
.venv/bin/python growatt_power_guard.py health-check --notify
.venv/bin/python growatt_power_guard.py ops-review --days 7
.venv/bin/python growatt_power_guard.py battery-alert
.venv/bin/python growatt_power_guard.py runtime-alert
.venv/bin/python growatt_power_guard.py auto-topup-check
.venv/bin/python growatt_power_guard.py topup-complete-check
.venv/bin/python growatt_power_guard.py estimate-charge-rate --wait-seconds 900
.venv/bin/python growatt_power_guard.py dashboard
.venv/bin/python growatt_power_guard.py dashboard-refresh --once
.venv/bin/python growatt_power_guard.py observability-refresh
.venv/bin/python growatt_power_guard.py dashboard-stale-alert
.venv/bin/python growatt_power_guard.py serve-dashboard
.venv/bin/python growatt_power_guard.py serve-discord-bot
.venv/bin/python growatt_power_guard.py pause --hours 6 --reason "maintenance"
.venv/bin/python growatt_power_guard.py pause-status
.venv/bin/python growatt_power_guard.py resume
.venv/bin/python growatt_power_guard.py schedule-preview
.venv/bin/python growatt_power_guard.py schedule-preview --days 14
.venv/bin/python growatt_power_guard.py profiles
.venv/bin/python growatt_power_guard.py set-profile estate-16h --reason "estate notice"
.venv/bin/python growatt_power_guard.py run-scheduled --profile estate-19h morning-preserve --dry-plan
```

## Run On A Cloud VPS

Use this if you do not want your laptop to stay on. The VPS only needs internet access; it does not need to be on your home WiFi because the script talks to Growatt/ShinePhone cloud.

On a fresh Ubuntu VPS:

```bash
sudo timedatectl set-timezone Africa/Lagos
sudo apt update
sudo apt install -y python3 python3-venv git cron
sudo systemctl enable --now cron
```

Copy this project folder to the VPS, then run:

```bash
cd ~/automation
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
nano .env
```

Set these values in `.env`:

```text
GROWATT_USERNAME=...
GROWATT_PASSWORD=...
GROWATT_PLANT_ID=your_plant_id
GROWATT_DEVICE_SN=your_device_sn
LOW_BATTERY_SOC=50
EMERGENCY_SOC=30
EMERGENCY_SOC_RECOVERY=35
GROWATT_CLOUD_FAILURE_ALERT_THRESHOLD=3
DASHBOARD_STALE_MINUTES=30
DRY_RUN=true
GROWATT_MODE_DRIVER=spf5000
```

Test it:

```bash
.venv/bin/python growatt_power_guard.py status
.venv/bin/python growatt_power_guard.py test-discord
.venv/bin/python growatt_power_guard.py preserve-battery
.venv/bin/python growatt_power_guard.py force-utility --reason "manual top-up"
.venv/bin/python growatt_power_guard.py return-sbu
.venv/bin/python growatt_power_guard.py watchdog-sbu
.venv/bin/python growatt_power_guard.py daily-summary
.venv/bin/python growatt_power_guard.py weekly-summary
.venv/bin/python growatt_power_guard.py rotate-logs
.venv/bin/python growatt_power_guard.py weather-threshold
.venv/bin/python growatt_power_guard.py validate-schedule
.venv/bin/python growatt_power_guard.py health-check
.venv/bin/python growatt_power_guard.py health-check --notify
.venv/bin/python growatt_power_guard.py ops-review --days 7
.venv/bin/python growatt_power_guard.py battery-alert
.venv/bin/python growatt_power_guard.py runtime-alert
.venv/bin/python growatt_power_guard.py auto-topup-check
.venv/bin/python growatt_power_guard.py topup-complete-check
.venv/bin/python growatt_power_guard.py estimate-charge-rate --wait-seconds 900
.venv/bin/python growatt_power_guard.py dashboard
.venv/bin/python growatt_power_guard.py dashboard-refresh --once
.venv/bin/python growatt_power_guard.py observability-refresh
```

## Pause Or Resume Automation

Pause only affects mode-changing commands: `preserve-battery`, `return-sbu`, and `watchdog-sbu`. Read-only commands such as `status`, `daily-summary`, `weekly-summary`, `weather-threshold`, `health-check`, `battery-alert`, and `dashboard` still run.

Mode-changing commands also use a local lock under `state/` so overlapping cron/manual runs do not issue conflicting Growatt mode commands. A stale lock clears automatically after 45 minutes.

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py pause --hours 6 --reason "inverter maintenance"
.venv/bin/python growatt_power_guard.py pause-status
.venv/bin/python growatt_power_guard.py resume
```

Pause state is stored locally under `state/`, which should not be committed.

After the command dry-run output is correct, set `DRY_RUN=false`, then preview and install the cloud cron schedule:

```bash
.venv/bin/python growatt_power_guard.py validate-schedule
./install_cloud_cron.sh --dry-run
./install_cloud_cron.sh
```

Verify the scheduled jobs:

```bash
crontab -l | grep growatt-power-guard
```

Logs go to:

```text
~/automation/logs/cron.log
~/automation/logs/growatt_power_guard.log
~/automation/logs/mode_decisions.csv
```

growatt_power_guard.log rotates automatically by size. To rotate cron.log on Linux, install the host logrotate rule:

```bash
cd ~/automation
sudo ./install_logrotate.sh
```

## Operations

Check current inverter state:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py status
```

Watch recent automation logs:

```bash
tail -n 120 ~/automation/logs/growatt_power_guard.log
tail -n 120 ~/automation/logs/cron.log
tail -n 40 ~/automation/logs/mode_decisions.csv
```

Post a manual Discord daily summary:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py daily-summary
```

Run a read-only health check:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py health-check
.venv/bin/python growatt_power_guard.py health-check --notify
```

Review the last week of local operations data:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py ops-review --days 7
.venv/bin/python growatt_power_guard.py ops-review --days 7 --json
.venv/bin/python growatt_power_guard.py ops-review --days 7 --notify
```

`ops-review` summarizes the latest dashboard snapshot, sunrise plan, mode audit rows, topup activity, estimated grid charge, target-reached, expired, legacy, and unclosed topup closures, failures, automation state, last mode change, and recommended follow-up. Its top-up outcome scorecard compares planned and actual duration, SOC gain, load, charge rate, and measured grid import. A separate morning-preservation scorecard models the observed no-Utility SOC path through the configured recovery hour and reports measured Utility import. Both classifications fail closed when evidence is incomplete and require three comparable outcomes before recommending a change. The command is read-only unless `--notify` is used, which posts the same review to Discord and exits with an error if delivery fails.

Run the emergency battery alert check manually:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py battery-alert
```

Post a weekly performance summary manually:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py weekly-summary
```

The weekly summary includes a threshold tuning block with the observed SOC range,
near-cutoff count, auto-topup start SOC, and a conservative recommendation on
whether to hold or trial a slightly lower `LOW_BATTERY_SOC`.

Generate the dashboard once:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py dashboard
```

Install the safe dashboard services:

```bash
cd ~/automation
./install_dashboard_service.sh
```

This installs:

```text
growatt-dashboard-refresh.service  refreshes dashboard.html and PVOutput every 10 minutes
growatt-dashboard-server.service   serves the static file on 127.0.0.1:8080
growatt-dashboard-stale-alert.timer checks dashboard freshness every 10 minutes
```

Browser refreshes do not call Growatt. Only the refresh service calls Growatt, and only on the configured interval.
The refresh service uses one Growatt status read for both the dashboard and PVOutput uploads, if PVOutput is enabled.
The dashboard includes a health badge that turns stale when `dashboard.html` is older than `DASHBOARD_STALE_MINUTES`.
Each refresh also appends a compact local snapshot to `logs/dashboard_metrics.jsonl`.
The dashboard uses that local history for PV/load/grid/SOC charts, so chart views do
not add extra Growatt API calls.
When `PANEL_KWP` and weather coordinates are configured, each refresh also
records the day-ahead PV estimate in local state. Completed days are compared
with Growatt's highest reported daily PV counter. The dashboard and
`dashboard.json` show forecast error, bias, sunny-day realization, and a
calibration recommendation. At least five completed days are required before
the system suggests changing `PANEL_PERFORMANCE_RATIO`; it never applies the
change automatically or uses calibration to issue inverter commands.
Each refresh also writes `dashboard.json` beside `dashboard.html`. The JSON file
contains the same live metrics, metric source paths, freshness metadata, schedule
summary, next automation action, PVOutput state, data-quality status,
`quality.data.reconciliation` energy-balance status, same-time daily insights,
and tonight risk planner data used by the dashboard. The built-in dashboard server exposes it at
`/dashboard.json` without making another Growatt API call. Treat the top-level
keys `generated_at`, `metrics`, `sources`, `planner`, `schedule`, `automation`,
`pvoutput`, `quality`, `history`, `assistant`, and `freshness` as the public
read-only dashboard contract for monitors and future apps. `freshness` includes
`last_successful_growatt_read_at` and `last_successful_pvoutput_upload_at` for
integration health checks. New keys may be added, but existing key meanings
should stay backward-compatible.

### Local Backup and Restore

Create a selective local backup of schedule overrides, the mode audit, dashboard
metric history, the daily energy ledger, the prepaid meter ledger, and forecast
calibration evidence:

```bash
.venv/bin/python growatt_power_guard.py backup-state
```

Backups are written with owner-only permissions under `backups/`, which is
ignored by Git. Credentials, `.env`, webhook URLs, Growatt session caches,
device identifiers, logs outside the mode audit, and alert state are excluded.

Restore a backup with:

```bash
.venv/bin/python growatt_power_guard.py restore-state backups/growatt-guard-YYYYMMDDTHHMMSS.backup.json
```

Active Utility ownership is excluded by default. For a deliberate disaster
recovery snapshot, use `backup-state --include-active-hold`. Restoring that
section requires `--allow-active-hold`, no existing hold/top-up, valid bounded
future timestamps, and a live read confirming the inverter is currently in
Utility-first mode. Invalid or expired ownership state is never restored.

### Encrypted Off-Site Backups

Production can wrap the selective recovery payload in AES-256 encryption,
verify it through an isolated offline restore, and upload only the ciphertext
to Backblaze B2. Install the root-owned service with:

```bash
./install_growatt_backup_service.sh
```

Copy `deploy/backup.env.example` to `/etc/growatt-guard/backup.env`, replace
every placeholder using credentials kept outside the repository, and set mode
`0600`. The service fails closed when encryption or B2 configuration is
missing. It never includes `.env`, Growatt sessions, provider identifiers, or
active Utility ownership.

Run and verify one backup before enabling the nightly timer:

```bash
sudo systemctl start growatt-backup.service
sudo journalctl -u growatt-backup.service -n 50 --no-pager
sudo systemctl enable --now growatt-backup.timer
```

For an isolated restore rehearsal, use a new scratch directory outside the
live application tree:

```bash
sudo growatt-restore-backup \
  /opt/growatt-guard/backups/growatt-YYYYMMDDTHHMMSSZ.backup.json.gpg \
  /tmp/growatt-restore-rehearsal
```

To use a 30-minute refresh interval instead:

```bash
cd ~/automation
DASHBOARD_REFRESH_MINUTES=30 ./install_dashboard_service.sh
```

View the dashboard from your laptop through an SSH tunnel:

```bash
ssh -L 8080:localhost:8080 ubuntu@YOUR_VPS_IP
```

Then open:

```text
http://localhost:8080/dashboard.html
```

Check service status:

```bash
.venv/bin/python growatt_power_guard.py service-status
.venv/bin/python growatt_power_guard.py service-status --json
.venv/bin/python growatt_power_guard.py deployment-preflight
.venv/bin/python growatt_power_guard.py deployment-preflight --json
sudo systemctl status growatt-dashboard-refresh.service
sudo systemctl status growatt-dashboard-server.service
sudo systemctl status growatt-dashboard-stale-alert.timer
```

`service-status` includes schedule lint, cron checks, dashboard/PVOutput
freshness, local pause/topup/lock state, and systemd active/enabled/restart
detail when systemd is available.

For support/debugging without exposing secrets:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py diagnostic-bundle
.venv/bin/python growatt_power_guard.py diagnostic-bundle --json
.venv/bin/python growatt_power_guard.py diagnostic-bundle --include-cloud
```

`diagnostic-bundle` is local/read-only unless `--include-cloud` is used. Use
`health-check` when you specifically want the full live cloud readiness check.

If PV values differ from the Growatt app, capture only redacted PV metric paths
and parser output:

```bash
.venv/bin/python growatt_power_guard.py pv-metric-probe
.venv/bin/python growatt_power_guard.py pv-metric-probe --json
```

The schedule preview also has a JSON form for monitoring or scripts:

```bash
.venv/bin/python growatt_power_guard.py schedule-preview --days 14 --json
```

Export upcoming mode-changing jobs to a calendar file without calling Growatt:

```bash
.venv/bin/python growatt_power_guard.py schedule-calendar --days 14 --output growatt-schedule.ics
```

`schedule-calendar` applies date overrides and skips replaced mode-changing jobs
by default. Add `--all` to include read-only monitoring jobs too.

Stale dashboard alerts use Discord when `DISCORD_WEBHOOK_URL` is configured and `DISCORD_NOTIFY_FAILURE=true`:

```text
DASHBOARD_STALE_MINUTES=30
```

Manual freshness check:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py dashboard-stale-alert
```

## Local application health watchdog

The optional watchdog checks other applications on the same host without
calling Growatt. Targets must use loopback HTTP endpoints and explicit Docker
container names. An optional fourth field sends a validated DNS Host header for
applications that enforce their public host name while the request itself
remains on loopback:

```text
APP_HEALTH_TARGETS=Summa|http://127.0.0.1:5080/health|summa-app-1,Garage|http://127.0.0.1:5081/health|garage-app-1,Family OS|http://127.0.0.1:5082/health|family-os-app-1,ChainSum|http://127.0.0.1:5083/health/ready|chainsum-app-1|app.example.invalid
APP_HEALTH_FAILURE_THRESHOLD=3
APP_HEALTH_TIMEOUT_SECONDS=5
APP_HEALTH_RECOVERY_ENABLED=true
APP_HEALTH_RECOVERY_COOLDOWN_MINUTES=60
APP_HEALTH_RECOVERY_WAIT_SECONDS=10
```

Install the five-minute systemd timer:

```bash
cd ~/automation
./install_app_health_monitor_service.sh
```

The service user must belong to the Docker group when automatic recovery is
enabled. Health checks and alerts still work without Docker access; a denied
restart is reported as the incident's recovery failure.

The first two failed checks only advance the persisted streak. At the third,
the watchdog sends one Discord incident notification and, when recovery is
enabled, makes one container restart attempt. It verifies health after the
restart and sends an automatic-recovery notification. A failed incident is not
restarted repeatedly; a later incident must also clear the one-hour cooldown.

Run a manual check without changing inverter mode:

```bash
.deploy/current/growatt-guard app-health-monitor
```

## PVOutput Upload

Enable PVOutput in `.env`:

```text
PVOUTPUT_ENABLED=true
PVOUTPUT_API_KEY=your_pvoutput_api_key
PVOUTPUT_SYSTEM_ID=your_pvoutput_system_id
```

Manual upload test:

```bash
cd ~/automation
.venv/bin/python growatt_power_guard.py pvoutput-upload
```

If the dashboard service is installed, do not run a separate `pvoutput-upload` cron job. The service runs `observability-refresh`, which reads Growatt once and uses that same status for both `dashboard.html` and PVOutput.

### Backfill historical generation

`pvoutput-backfill` imports completed daily generation only; it never sends an
inverter command. It is preview-only unless `--apply` is present, skips dates
already present in PVOutput, and reports differing dates as conflicts instead
of overwriting them.

The Growatt legacy API does not return authoritative daily history for every
storage/SPF plant. Use either an official Growatt OpenAPI token or export the
Energy view from ShineServer and save it as CSV. CSV input needs a date column
and a generated-energy column such as `PV Generation (kWh)`; explicit `(Wh)`
headers are also supported.

Preview a ShineServer export and review the generated JSON report:

```bash
.deploy/current/growatt-guard pvoutput-backfill \
  --input /path/to/growatt-history.csv
```

Alternatively, set `GROWATT_API_TOKEN` and the existing `GROWATT_PLANT_ID`, then
provide the first date to read from the official API:

```bash
.deploy/current/growatt-guard pvoutput-backfill --from 2026-01-01
```

After reviewing the missing dates, totals, and conflicts, set `DRY_RUN=false`
and apply only the missing dates:

```bash
.deploy/current/growatt-guard pvoutput-backfill \
  --input /path/to/growatt-history.csv \
  --apply
```

PVOutput donation accounts can accept up to 100 daily outputs in one batch.
If batching is unavailable, the command falls back to individual uploads and
keeps eight hourly requests in reserve for the live observability service.
Rerunning is resumable because dates successfully added are discovered and
skipped. A successful apply also seeds `history/daily_generation.jsonl`, the
durable local daily-generation ledger; this applies even when PVOutput was
already complete and no upload was needed. After that one-time seed, completed
days are added automatically from a late-evening observability sample. Existing
daily rows are never silently replaced. Use `--overwrite-conflicts` only after
independently verifying the Growatt value for every reported conflict.

`solar-reconcile` (nightly at 00:20) compares the last seven finalized days in
`history/daily_generation.jsonl` with PVOutput, repairs gaps and drift beyond
0.2 kWh or 2%, and posts a Discord summary when it changed anything. The same
pass also keeps `history/bypass_daily.jsonl`, the per-day bypass rollup that
makes month-scale bypass reporting possible after the eight-day metric history
has rotated away.

## Expose Dashboard On A Domain

Recommended public URL: a subdomain such as `dashboard.example.com` rather than a root domain, so it does not collide with any main website.

The dashboard is read-only and the Python server binds to `127.0.0.1` by default, but the page and `/dashboard.json` still reveal operational details: battery SOC, output mode, load/grid/PV power, schedule timing, freshness timestamps, PVOutput state, and recent local history. Use the reverse proxy with basic auth for any internet-facing deployment. Only disable basic auth for a deliberately public status page after accepting that exposure.

1. Create a DNS record:

```text
Type: A
Name: dashboard
Value: YOUR_VPS_PUBLIC_IP
```

2. Make sure ports `80` and `443` are open in your VPS firewall/security group.

3. Install the local dashboard services first:

```bash
cd ~/automation
./install_dashboard_service.sh
```

4. Install the HTTPS reverse proxy with basic auth:

```bash
cd ~/automation
DASHBOARD_DOMAIN=dashboard.example.com DASHBOARD_EMAIL=you@example.com ./install_dashboard_proxy.sh
```

It will prompt for a dashboard password. The public dashboard URL will be:

```text
https://dashboard.example.com/dashboard.html
```

The Python dashboard server still listens only on `127.0.0.1:8080`; Nginx is what exposes HTTPS publicly.

To expose the dashboard without basic auth:

```bash
cd ~/automation
DASHBOARD_AUTH_ENABLED=false DASHBOARD_DOMAIN=dashboard.example.com DASHBOARD_EMAIL=you@example.com ./install_dashboard_proxy.sh
```

## Growatt Cloud Flakiness Alerts

Transient Growatt/ShinePhone cloud failures are tracked as a streak so Discord does not alert on every one-off blip. The default is:

```text
GROWATT_CLOUD_FAILURE_ALERT_THRESHOLD=3
```

After 3 consecutive Growatt cloud login/status failures, Discord gets one alert. When a later Growatt read succeeds, the streak is cleared and Discord gets a recovery message.

## Schedule Overrides

Use date overrides for temporary estate schedule changes without editing `schedule.json`.

```bash
cd ~/automation
cp schedule_overrides.example.json schedule_overrides.json
nano schedule_overrides.json
.venv/bin/python growatt_power_guard.py validate-schedule
./install_cloud_cron.sh
```

Example: skip the afternoon outage automation on a specific date:

```json
{
  "dates": {
    "2026-06-26": {
      "note": "No afternoon outage today",
      "skip": [
        "afternoon-preserve-early",
        "afternoon-preserve-retry",
        "afternoon-preserve",
        "afternoon-return-sbu",
        "afternoon-watchdog"
      ]
    }
  }
}
```

The local `schedule_overrides.json` file is ignored by Git so VPS-specific calendar changes stay private.

Change the battery preservation threshold:

```bash
nano ~/automation/.env
```

Then edit:

```text
LOW_BATTERY_SOC=50
EMERGENCY_SOC=30
EMERGENCY_SOC_RECOVERY=35
```

Update the VPS from GitHub:

```bash
cd ~/automation
./update_server.sh
```

The checkout is now a deployment controller rather than the live runtime.
`update_server.sh` installs the fully pinned `requirements.lock`, runs the
offline verification suite, builds a wheel, and stages it in
`.deploy/releases/<commit>`. Mutable `.env`, `state/`, `logs/`, backups,
schedule overrides, and dashboard files remain under `~/automation`. After the
staged wheel and schedule pass validation, `.deploy/current` switches
atomically and cron/systemd are restarted against that release. The three most
recent packaged releases are retained.

If dependency installation, compilation, tests, schedule validation, service
restart, or the final health check fails, the script restores the previous
checkout/runtime before returning an error. On the first packaged deployment,
it can fall back to the former checkout-based services.

`update_server.sh` runs `deployment-preflight`, prints the same preflight summary, and refuses to continue while `state/topup_active.json` or `state/utility_hold.json` exists. To wait safely without cancelling or changing the hold, use `./update_server.sh --wait-for-clear 120`; it rechecks once per minute and exits without updating if the window never clears. Use `--no-notify` as well if you want the health check printed only in the terminal.

Pause the cloud schedule:

```bash
crontab -l | grep -v growatt-power-guard | crontab -
```

Reinstall the current schedule:

```bash
cd ~/automation
.deploy/current/growatt-guard validate-schedule
GROWATT_GUARD_RUNTIME_ROOT="$PWD/.deploy/current" ./install_cloud_cron.sh
```

## Public Repo Safety

This project can be public, but keep real secrets and device identifiers out of GitHub.

Safe to publish:

```text
growatt_power_guard.py
growatt_guard/
pyproject.toml
requirements.txt
requirements.lock
requirements-build.lock
verify_local.sh
README.md
RUNBOOK.md
.env.example
schedule.json
install_cloud_cron.sh
update_server.sh
install_dashboard_service.sh
install_app_health_monitor_service.sh
install_dashboard_proxy.sh
install_discord_bot_service.sh
schedule_overrides.example.json
tests/
.gitignore
```

Do not publish:

```text
.env
logs/
state/
growatt-probe-*.json
schedule_overrides.json
dashboard.html
dashboard.json
growatt-schedule.ics
backups/
*.backup.json
```

Before pushing, check for private values:

```bash
grep -R "your_real_username\|your_real_device_serial\|your_real_plant_id" .
```
