"""Read-only morning watch: test the open Standing Watch conditions once a day.

It replaces the daily manual morning read (ROADMAP N34). After the morning
outage window it reads the previous night and that morning from local files
only -- the mode decision audit and the dashboard snapshot history -- and
reports every watch condition that fired. With ``--notify`` it posts one
Discord embed when something fired and stays silent on a clean morning.

Read-only: it adds no Growatt API calls and changes no inverter mode.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any

from growatt_guard.audit import parse_audit_float, parse_audit_timestamp, read_mode_audit_rows, real_audit_rows
from growatt_guard.config import Config
from growatt_guard.dashboard_metrics import read_dashboard_metrics_history
from growatt_guard.load_learning import resolve_timezone
from growatt_guard.notifications import embed_morning_watch, send_discord_embed
from growatt_guard.schedule import outages_for_date, validate_schedule
from growatt_guard.state import read_morning_watch_state, write_morning_watch_state
from growatt_guard.supply_history import build_supply_report

# The morning outage is the first scheduled window that starts before noon.
MORNING_WINDOW_LATEST_START = dt.time(12, 0)
# Pre-cut preserve jobs run in the three hours before the morning window.
PRE_CUT_LOOKBACK = dt.timedelta(hours=3)
# The night's plan is the last top-up started between these local times.
NIGHT_PLAN_EARLIEST = dt.time(12, 0)
SUNRISE_SHORTFALL_POINTS = 3.0
CLAMPED_TARGET_SOC = 99.5
SUNRISE_SAMPLE_TOLERANCE = dt.timedelta(minutes=20)
SCHEDULED_START_SAMPLE_TOLERANCE = dt.timedelta(minutes=20)
SUNNY_PV_BELOW_LOAD_MINUTES = 30.0
# Only a skipped SBU return can leave the inverter on Utility through the cut.
# Replaying 2026-11-24..12-04 showed every other lock-skip (the every-minute
# top-up check colliding with a preserve job) and every topup-skipped-short
# (a sub-20-minute plan) to be routine, so they are not reported.
SBU_RETURN_COMMANDS = ("return-sbu", "watchdog-sbu")
SBU_CONFIRM_ACTIONS = ("switch-to-sbu", "verified-sbu", "no-change")
SBU_CONFIRM_WINDOW = dt.timedelta(minutes=15)

_NOTE_PAIR = re.compile(r"(\w+)=([^,]+)")
_HOURS_TO_SUNRISE = re.compile(r"([\d.]+)h to sunrise")


def parse_note(note: str) -> dict[str, str]:
    """``key=value`` pairs from an audit note; free text between them is ignored."""
    return {key: value.strip() for key, value in _NOTE_PAIR.findall(note or "")}


def _float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _local(value: dt.datetime, tz: dt.tzinfo | None) -> dt.datetime:
    # The audit writes naive local timestamps; read them in the schedule's zone.
    if value.tzinfo is None:
        return value.replace(tzinfo=tz) if tz is not None else value.astimezone()
    return value.astimezone(tz) if tz is not None else value.astimezone()


def _at(day: dt.date, clock: str | dt.time, tz: dt.tzinfo | None) -> dt.datetime:
    if isinstance(clock, str):
        hour, minute = (int(part) for part in clock.split(":", 1))
        clock = dt.time(hour, minute)
    naive = dt.datetime.combine(day, clock)
    return naive.replace(tzinfo=tz) if tz is not None else naive.astimezone()


def _hhmm(value: dt.datetime | None) -> str:
    return value.strftime("%H:%M") if value is not None else "?"


def _pct(value: float | None) -> str:
    return f"{value:g}%" if value is not None else "?"


def morning_window(outage_windows: list[dict[str, str]], day: dt.date) -> dict[str, str] | None:
    """The day's first scheduled outage window that starts before noon, if any."""
    candidates = [
        window for window in outages_for_date(outage_windows, day)
        if dt.time.fromisoformat(window["start"]) < MORNING_WINDOW_LATEST_START
    ]
    return min(candidates, key=lambda window: window["start"]) if candidates else None


def _timed_rows(rows: list[dict[str, str]], tz: dt.tzinfo | None) -> list[tuple[dt.datetime, dict[str, str]]]:
    timed = []
    for row in rows:
        timestamp = parse_audit_timestamp(row.get("timestamp", ""))
        if timestamp is not None:
            timed.append((_local(timestamp, tz), row))
    timed.sort(key=lambda item: item[0])
    return timed


def _timed_samples(rows: list[dict[str, Any]], tz: dt.tzinfo | None) -> list[tuple[dt.datetime, dict[str, Any]]]:
    timed = []
    for row in rows:
        text = row.get("timestamp")
        if not isinstance(text, str):
            continue
        try:
            timestamp = dt.datetime.fromisoformat(text)
        except ValueError:
            continue
        timed.append((_local(timestamp, tz), row))
    timed.sort(key=lambda item: item[0])
    return timed


def _nearest_sample(
    samples: list[tuple[dt.datetime, dict[str, Any]]],
    when: dt.datetime,
    tolerance: dt.timedelta,
) -> tuple[dt.datetime, dict[str, Any]] | None:
    near = [item for item in samples if abs(item[0] - when) <= tolerance and _float(item[1].get("soc")) is not None]
    return min(near, key=lambda item: abs(item[0] - when)) if near else None


def _longest_pv_below_load_run(
    samples: list[tuple[dt.datetime, dict[str, Any]]],
) -> tuple[dt.datetime, dt.datetime] | None:
    """First and last reading of the longest unbroken run of readings with PV below load."""
    best: tuple[dt.datetime, dt.datetime] | None = None
    run_start: dt.datetime | None = None
    for timestamp, row in samples:
        pv, load = _float(row.get("pv_w")), _float(row.get("load_w"))
        if pv is None or load is None or pv >= load:
            run_start = None
            continue
        run_start = run_start or timestamp
        if best is None or timestamp - run_start > best[1] - best[0]:
            best = (run_start, timestamp)
    return best


def _trigger(watch: str, title: str, detail: str) -> dict[str, str]:
    return {"watch": watch, "title": title, "detail": detail}


def evaluate_morning_watch(
    audit_rows: list[dict[str, str]],
    metric_rows: list[dict[str, Any]],
    outage_windows: list[dict[str, str]],
    *,
    day: dt.date,
    tz: dt.tzinfo | None = None,
) -> dict[str, Any]:
    """Every open watch condition that fired over the night before ``day`` and its morning.

    The night runs from noon the day before to the end of the morning outage
    window (noon when the day has none). Returns the facts it read alongside
    the triggers so a clean morning still prints a useful one-line record.
    """
    window = morning_window(outage_windows, day)
    night_start = _at(day - dt.timedelta(days=1), NIGHT_PLAN_EARLIEST, tz)
    cut_start = _at(day, window["start"], tz) if window else None
    night_end = _at(day, window["end"], tz) if window else _at(day, MORNING_WINDOW_LATEST_START, tz)

    rows = [
        (timestamp, row) for timestamp, row in _timed_rows(real_audit_rows(audit_rows), tz)
        if night_start <= timestamp < night_end
    ]
    samples = _timed_samples(metric_rows, tz)
    triggers: list[dict[str, str]] = []
    facts: dict[str, Any] = {
        "date": day.isoformat(),
        "morning_window": f"{window['start']}-{window['end']}" if window else None,
    }

    # N5: a top-up that ended inside a preserve window under the threshold kept its hold.
    for timestamp, row in rows:
        if row.get("action") != "topup-complete-deferred":
            continue
        follow = next(
            (
                (later_ts, later)
                for later_ts, later in rows
                if later_ts > timestamp and later.get("command") == "return-sbu"
            ),
            None,
        )
        outcome = (
            f"next return-sbu at {_hhmm(follow[0])}: {follow[1].get('action') or '?'}"
            if follow else "no return-sbu row yet"
        )
        triggers.append(_trigger(
            "N5",
            "Top-up completion deferred inside a preserve window",
            f"{_hhmm(timestamp)} at {_pct(parse_audit_float(row, 'soc'))}; {outcome}.",
        ))

    # Night plan and the SOC it arrived at sunrise.
    plans = [(timestamp, row) for timestamp, row in rows if row.get("action") == "auto-topup-started"]
    if plans:
        plan_ts, plan_row = plans[-1]
        note = plan_row.get("note", "")
        fields = parse_note(note)
        target = _float(fields.get("target_soc"))
        sunrise_target = _float(fields.get("sunrise_target_soc"))
        hours_match = _HOURS_TO_SUNRISE.search(note)
        sunrise = plan_ts + dt.timedelta(hours=float(hours_match.group(1))) if hours_match else None
        sunrise_sample = _nearest_sample(samples, sunrise, SUNRISE_SAMPLE_TOLERANCE) if sunrise else None
        sunrise_soc = _float(sunrise_sample[1].get("soc")) if sunrise_sample else None
        clamped = target is not None and target >= CLAMPED_TARGET_SOC
        facts.update({
            "plan_at": _hhmm(plan_ts),
            "plan_target_soc": target,
            "sunrise_target_soc": sunrise_target,
            "sunrise_at": _hhmm(sunrise),
            "sunrise_soc": sunrise_soc,
            "plan_clamped": clamped,
        })
        if (
            not clamped
            and sunrise_target is not None
            and sunrise_soc is not None
            and sunrise_soc < sunrise_target - SUNRISE_SHORTFALL_POINTS
        ):
            triggers.append(_trigger(
                "sunrise",
                "Arrived at sunrise short of the night plan",
                (
                    f"{_pct(sunrise_soc)} at {_hhmm(sunrise_sample[0])} against a sunrise target of "
                    f"{_pct(sunrise_target)}; the {_hhmm(plan_ts)} plan's completion target "
                    f"{_pct(target)} was not clamped, so check the load estimate and the window outcome."
                ),
            ))

    # An SBU return or watchdog that a held command lock skipped, with no SBU
    # confirmation after it. Usually the lock holder returns SBU itself seconds
    # later (2026-11-23 07:55), which is not worth an alert.
    for timestamp, row in rows:
        if row.get("action") != "lock-skip" or row.get("command") not in SBU_RETURN_COMMANDS:
            continue
        confirmed = any(
            timestamp < later_ts <= timestamp + SBU_CONFIRM_WINDOW
            and later.get("command") in SBU_RETURN_COMMANDS
            and later.get("action") in SBU_CONFIRM_ACTIONS
            for later_ts, later in rows
        )
        if not confirmed:
            triggers.append(_trigger(
                "lock-skip",
                f"{row.get('command') or '?'} {row.get('action')}",
                f"{_hhmm(timestamp)} at {_pct(parse_audit_float(row, 'soc'))}: {(row.get('note') or '').strip()[:200]}",
            ))

    if cut_start is not None:
        pre_cut = [
            (timestamp, row) for timestamp, row in rows
            if cut_start - PRE_CUT_LOOKBACK <= timestamp < cut_start and row.get("command") == "preserve-battery"
        ]
        holds = [(timestamp, row) for timestamp, row in pre_cut if row.get("action") == "switch-to-utility"]
        facts["morning_holds"] = len(holds)

        # N29/N33: more than one preserve hold before the morning cut.
        if len(holds) >= 2:
            triggers.append(_trigger(
                "N29",
                f"{len(holds)} preserve holds before the morning cut",
                ", ".join(
                    f"{_hhmm(timestamp)} at {_pct(parse_audit_float(row, 'soc'))} "
                    f"({row.get('weather_category') or '?'} {_pct(parse_audit_float(row, 'threshold'))})"
                    for timestamp, row in holds
                ) + ".",
            ))

        last = pre_cut[-1] if pre_cut else None
        threshold = parse_audit_float(last[1], "threshold") if last else None
        category = (last[1].get("weather_category") or "").strip() if last else ""
        facts.update({"threshold": threshold, "weather_category": category or None})

        scheduled_sample = _nearest_sample(
            [item for item in samples if item[0] <= cut_start], cut_start, SCHEDULED_START_SAMPLE_TOLERANCE,
        )
        scheduled_soc = _float(scheduled_sample[1].get("soc")) if scheduled_sample else None
        facts["scheduled_start_soc"] = scheduled_soc

        day_rows = [row for timestamp, row in samples if timestamp.date() == day]
        report = build_supply_report(
            day_rows, [window], now=night_end, tz=tz, days=1,
        )
        cut = next(
            (
                event for event in report["events"]
                if event.get("kind") == "cut" and event.get("date") == day.isoformat()
            ),
            None,
        )
        cut_soc = None
        if cut is not None:
            cut_soc = _float(cut.get("soc_before"))
            if cut_soc is None:
                cut_soc = _float(cut.get("soc_at_start"))
            facts.update({"cut_start_by": (cut.get("start_by") or "")[11:16] or None, "cut_soc": cut_soc})
        else:
            facts.update({"cut_start_by": None, "cut_soc": None})

        # N30/N31: the morning cut started below the threshold the last pre-cut job used.
        if threshold is not None:
            below = []
            if scheduled_soc is not None and scheduled_soc < threshold:
                below.append(f"{_pct(scheduled_soc)} at the scheduled {window['start']} start")
            if cut_soc is not None and cut_soc < threshold:
                below.append(f"{_pct(cut_soc)} when supply went off by {facts['cut_start_by']}")
            if below:
                triggers.append(_trigger(
                    "N30",
                    "Morning cut started below the preserve threshold",
                    (
                        f"{'; '.join(below)}, under the {category or '?'} {_pct(threshold)} threshold "
                        f"the {_hhmm(last[0])} job used."
                    ),
                ))

        # N31's reopen case: a sunny-threshold morning that started the cut under
        # the threshold while PV stayed below load. PV below load alone is not
        # enough (2026-11-27 started at 40% against 35% and stayed safe).
        if category == "sunny" and cut is not None and cut_soc is not None and threshold is not None and cut_soc < threshold:
            start = dt.datetime.fromisoformat(cut["start_by"])
            end = dt.datetime.fromisoformat(cut["end_after"])
            longest = _longest_pv_below_load_run(
                [(timestamp, row) for timestamp, row in samples if start <= timestamp <= end]
            )
            span = (longest[1] - longest[0]).total_seconds() / 60.0 if longest else 0.0
            if longest and span >= SUNNY_PV_BELOW_LOAD_MINUTES:
                triggers.append(_trigger(
                    "N31",
                    "Sunny threshold but PV stayed below load during the cut",
                    (
                        f"PV below load from {_hhmm(longest[0])} to {_hhmm(longest[1])} "
                        f"({span:.0f} min) after supply went off; the {_hhmm(last[0])} job used sunny "
                        f"{_pct(threshold)}."
                    ),
                ))

    return {"facts": facts, "triggers": triggers}


def format_morning_watch(result: dict[str, Any]) -> str:
    facts = result["facts"]
    lines = [f"Morning watch for {facts['date']} (morning window {facts.get('morning_window') or 'none'})"]
    if "plan_at" in facts:
        lines.append(
            f"  Night plan {facts['plan_at']}: completion target {_pct(facts.get('plan_target_soc'))}"
            f"{' (clamped)' if facts.get('plan_clamped') else ''}, sunrise target "
            f"{_pct(facts.get('sunrise_target_soc'))}; sunrise ~{facts.get('sunrise_at')} at "
            f"{_pct(facts.get('sunrise_soc'))}"
        )
    else:
        lines.append("  Night plan: no top-up started")
    if facts.get("morning_window"):
        lines.append(
            f"  Pre-cut: {facts.get('morning_holds', 0)} hold(s); last job {facts.get('weather_category') or '?'} "
            f"{_pct(facts.get('threshold'))}; SOC {_pct(facts.get('scheduled_start_soc'))} at the scheduled start; "
            + (
                f"supply off by {facts['cut_start_by']} at {_pct(facts.get('cut_soc'))}"
                if facts.get("cut_start_by") else "no observed cut"
            )
        )
    if result["triggers"]:
        lines.append(f"Fired ({len(result['triggers'])}):")
        lines.extend(f"  [{t['watch']}] {t['title']}: {t['detail']}" for t in result["triggers"])
    else:
        lines.append("Clean: no watch condition fired.")
    return "\n".join(lines)


def command_morning_watch(
    config: Config,
    *,
    date: str | None = None,
    notify: bool = False,
    json_output: bool = False,
    now: dt.datetime | None = None,
) -> int:
    schedule = validate_schedule()
    tz = resolve_timezone(schedule.get("timezone")) or resolve_timezone(config.weather_timezone)
    now = _local(now or dt.datetime.now().astimezone(), tz)
    day = dt.date.fromisoformat(date) if date else now.date()
    history_days = max((now.date() - day).days + 2, 2)
    result = evaluate_morning_watch(
        read_mode_audit_rows(),
        read_dashboard_metrics_history(now=now, days=history_days),
        schedule.get("outage_windows") or [],
        day=day,
        tz=tz,
    )
    result["profile"] = schedule.get("active_profile")

    if json_output:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(format_morning_watch(result))

    if not notify:
        return 0
    state = read_morning_watch_state() or {}
    if state.get("last_date") == day.isoformat():
        print(f"Morning watch for {day.isoformat()} already ran at {state.get('ran_at', '?')}; not posting again.")
        return 0
    sent = None
    if result["triggers"] and not config.dry_run:
        sent = send_discord_embed(config, embed_morning_watch(result))
    write_morning_watch_state(day.isoformat(), [t["watch"] for t in result["triggers"]], sent)
    return 0
