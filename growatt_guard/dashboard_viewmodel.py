from __future__ import annotations
import datetime as dt
import logging
from pathlib import Path
from typing import Any

from growatt_guard.exceptions import GrowattGuardError
from growatt_guard.pvoutput import read_pvoutput_state
from growatt_guard.operational_status import build_sbu_guard_status
from growatt_guard.audit import build_chart_data, read_mode_audit_rows
from growatt_guard.daily_generation import build_daily_energy_view, build_energy_rankings, read_daily_generation
from growatt_guard.growatt_api import (
    detect_unexpected_grid_bypass, estimate_charge_time, estimate_runtime,
    extract_battery_status, extract_first_metric, extract_spf_output_source,
    format_battery_temperature, format_duration_minutes, parse_number, resolve_soc,
)
from growatt_guard.dashboard_metrics import (
    _fmt_kwh, _fmt_pct, _fmt_w, _history_with_live, build_dashboard_history_payload,
    extract_dashboard_metric_sources, extract_dashboard_metrics,
)
from growatt_guard.load_learning import resolve_timezone
from growatt_guard.load_profile import build_load_profile_report
from growatt_guard.supply_history import build_supply_report, supply_on
from growatt_guard.utility_units import (
    build_utility_report,
    read_utility_tariff,
    read_utility_units,
)
from growatt_guard.dashboard_insights import (
    build_dashboard_daily_insights, build_dashboard_data_quality, build_tonight_risk,
    compute_tonight_safe,
)
from growatt_guard.dashboard_planning import (
    _capped_solar_run,
    _numeric_metric,
    build_dashboard_assistant_summary, build_dashboard_daily_mix,
    build_dashboard_energy_outlook, build_dashboard_home_status,
    build_dashboard_next_action, build_dashboard_recommendations,
)
from growatt_guard.state import (
    is_recent_sbu_return, outage_mode, pause_message, parse_utc_datetime,
    read_battery_alert_state, read_discharge_rate_history,
    read_growatt_cloud_failure_state, read_pause_state,
    read_utility_hold_state, utc_now,
)
from growatt_guard.outage_days import outage_gate_source, outage_mode_label, today_is_outage_day
from growatt_guard.schedule import (
    cron_matches, format_outage_windows, next_scheduled_runs, schedule_job_id,
    schedule_job_tokens, today_schedule_override,
)

from growatt_guard.dashboard_render_components import format_duration, _status_badge_class

def _learned_discharge_load_w() -> float | None:
    """Average discharge reading the planner uses as the top-up load."""
    history = read_discharge_rate_history()
    rates = [row["rate_w"] for row in history if isinstance(row.get("rate_w"), (int, float))]
    return sum(rates) / len(rates) if len(rates) >= 2 else None


DASHBOARD_SUPPLY_DAYS = 7


def _supply_view(
    metric_history: list[dict[str, Any]],
    schedule: dict[str, Any],
    now: dt.datetime,
    tz: dt.tzinfo | None,
) -> dict[str, Any] | None:
    """Observed cuts for the last week, plus the supply state at the latest reading."""
    try:
        report = build_supply_report(
            metric_history,
            schedule.get("outage_windows") or [],
            now=now,
            tz=tz,
            days=DASHBOARD_SUPPLY_DAYS,
        )
    except Exception:  # noqa: BLE001 - a supply view failure must not break the dashboard
        logging.exception("Could not build the observed supply view")
        return None
    latest = next((row for row in reversed(metric_history) if supply_on(row) is not None), None)
    current: dict[str, Any] | None = None
    if latest is not None:
        current = {"on": supply_on(latest), "at": latest.get("timestamp"), "grid_v": latest.get("grid_v")}
        ongoing = next(
            (event for event in reversed(report["events"]) if event.get("ongoing")),
            None,
        )
        if not current["on"] and ongoing is not None:
            current["off_after"] = ongoing.get("start_after")
            current["off_by"] = ongoing.get("start_by")
            current["soc_at_start"] = ongoing.get("soc_at_start")
    report["current"] = current
    return report


def _load_profile_view(
    metric_history: list[dict[str, Any]],
    now: dt.datetime,
    tz: dt.tzinfo | None,
) -> dict[str, Any] | None:
    """Shadow hour-of-day load profile and tonight's comparison with the band planner."""
    try:
        return build_load_profile_report(metric_history, read_discharge_rate_history(), now=now, tz=tz)
    except Exception:  # noqa: BLE001 - a shadow view failure must not break the dashboard
        logging.exception("Could not build the hourly load profile view")
        return None


def _utility_units_view(now: dt.datetime, tz: dt.tzinfo | None) -> dict[str, Any] | None:
    """Prepaid meter balance, burn and period consumption, plus the inverter split."""
    try:
        return build_utility_report(
            read_utility_units(),
            now=now,
            tz=tz,
            daily_rows=read_daily_generation(),
            tariff_rates=read_utility_tariff(),
        )
    except Exception:  # noqa: BLE001 - a meter ledger failure must not break the dashboard
        logging.exception("Could not build the utility units view")
        return None


def _first_number(status: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    found = extract_first_metric(status, keys)
    return parse_number(found[0]) if found else None


def _device_view(status: dict[str, Any], now: dt.datetime | None = None) -> dict[str, Any]:
    """Device readings the renderer shows, read once from the raw status."""
    resolved = resolve_soc(status)
    soc_result = resolved.as_tuple()
    output_source = extract_spf_output_source(status)
    bypass = detect_unexpected_grid_bypass(status, recent_sbu_return=is_recent_sbu_return(now=now))
    return {
        "soc": soc_result[0] if soc_result else None,
        "soc_bms": resolved.bms if resolved.diverged else None,
        "output_source": (
            {"code": output_source[0], "label": output_source[1]} if output_source else None
        ),
        "bypass": {"detected": bool(bypass["detected"]), "reason": str(bypass.get("reason") or "")},
        "battery_status": extract_battery_status(status) or "",
        "load_percent": _first_number(status, ("loadPercent", "loadPercent1")),
        "battery_voltage": _first_number(status, ("vBat", "vBat1", "vbat")),
        "battery_temperature": format_battery_temperature(status),
    }


_PV_FORECAST_VIEW_KEYS = (
    "panel_kwp",
    "weather_adjusted",
    "base_tomorrow_kwh",
    "weather_adjustment_factor",
    "weather_adjustment_source",
    "tomorrow_weather_category",
    "tomorrow_cloud_cover",
    "tomorrow_precipitation_mm",
    "today_weather_adjusted",
    "base_today_remaining_kwh",
    "today_weather_adjustment_factor",
    "today_weather_adjustment_source",
    "today_weather_category",
    "calibration",
)


def _pv_forecast_view(pv_forecast: dict[str, Any] | None) -> dict[str, Any] | None:
    if not pv_forecast:
        return None
    return {key: pv_forecast.get(key) for key in _PV_FORECAST_VIEW_KEYS}


def _build_energy_history_payload(
    now: dt.datetime,
    live_metrics: dict[str, Any],
) -> dict[str, Any]:
    daily_view = build_daily_energy_view(read_daily_generation(), today=now.date())
    return {
        **daily_view,
        "rankings": build_energy_rankings(daily_view),
        # Today is not in the ledger until it finalizes after midnight; the
        # Energy Trend chart shows these live counters as a day in progress.
        "today": {
            "date": now.date().isoformat(),
            "solar_kwh": _numeric_metric(live_metrics.get("pv_today_kwh")),
            "load_kwh": _numeric_metric(live_metrics.get("load_today_kwh")),
            "utility_kwh": _numeric_metric(live_metrics.get("grid_today_kwh")),
        },
    }


def _utility_hold_detail(hold_state: dict[str, Any] | None) -> str:
    if not hold_state or hold_state.get("ownership") not in ("owned", "adopted"):
        return ""
    ownership = str(hold_state.get("ownership", "owned")).capitalize()
    target = hold_state.get("target_soc")
    eta = ""
    expiry = str(hold_state.get("max_expiry") or "")
    if expiry:
        try:
            remaining = int(max(0, (parse_utc_datetime(expiry) - utc_now()).total_seconds() // 60))
        except ValueError:
            remaining = None
        if remaining is not None:
            eta = f" · ETA {remaining}m"
    target_text = f"{target:.0f}%" if isinstance(target, (int, float)) else "?"
    return f"{ownership} Utility hold · returning to SBU at {target_text}{eta}"


def _battery_runtime(
    live_metrics: dict[str, Any],
    soc: float | None,
    battery_capacity_wh: float,
    battery_bms_cutoff_soc: float,
) -> dict[str, str]:
    display = "—"
    note = "Usable energy unavailable"
    if battery_capacity_wh > 0 and soc is not None:
        usable_kwh = max(0.0, (soc - battery_bms_cutoff_soc) / 100.0 * battery_capacity_wh / 1000.0)
        note = f"Usable to {_fmt_pct(battery_bms_cutoff_soc)} floor: {_fmt_kwh(usable_kwh)}"
    elif battery_capacity_wh > 0:
        note = "Capacity " + _fmt_kwh(battery_capacity_wh / 1000.0)
    net_w = _numeric_metric(live_metrics.get("battery_net_w"))
    if net_w is not None and battery_capacity_wh > 0 and soc is not None:
        if net_w > 0:
            if net_w < 200:
                display = "PV covering load"
                note = f"Live battery draw only {_fmt_w(net_w)}"
            else:
                runtime_min = estimate_runtime(soc, net_w, battery_capacity_wh, battery_bms_cutoff_soc)
                if runtime_min is not None:
                    display = format_duration_minutes(runtime_min) + " remaining"
        elif net_w < 0:
            charge_min = estimate_charge_time(soc, abs(net_w), battery_capacity_wh)
            if charge_min is not None:
                display = format_duration_minutes(charge_min) + " to full"
    return {"display": display, "note": note}


def build_dashboard_data_payload(
    status: dict[str, Any],
    schedule: dict[str, Any],
    overrides: dict[str, Any],
    threshold_decision: Any,
    stale_after_minutes: float = 30,
    battery_capacity_wh: float = 0.0,
    battery_bms_cutoff_soc: float = 25.0,
    hours_to_sunrise: float | None = None,
    battery_charge_rate_w: float = 0.0,
    auto_topup_target_soc: float = 0.0,
    auto_topup_solar_skip_min_margin_minutes: float = 0.0,
    auto_topup_headroom_soc: float = 0.0,
    metrics_history: list[dict[str, Any]] | None = None,
    hours_to_sunset: float | None = None,
    pv_forecast: dict[str, Any] | None = None,
    min_sbu_return_soc: float = 30.0,
    topup_status: dict[str, Any] | None = None,
    now: dt.datetime | None = None,
    auto_topup_min_minutes: float = 0.0,
    tonight_floor_soc: float = 35.0,
    tonight_comfortable_soc: float = 45.0,
    load_profile_history: list[dict[str, Any]] | None = None,
    auto_topup_recency_blend_weight: float = 0.5,
) -> dict[str, Any]:
    now = now or dt.datetime.now().astimezone()
    site_tz = resolve_timezone(schedule.get("timezone"))
    live_metrics = extract_dashboard_metrics(status, now=now)
    metric_history = _history_with_live(metrics_history or [], live_metrics)
    profile_history = (
        _history_with_live(load_profile_history, live_metrics)
        if load_profile_history is not None
        else metric_history
    )
    today_override = today_schedule_override(overrides, now.date())
    today_jobs = _today_job_rows(schedule, today_override, now.date())
    schedule_timeline = build_dashboard_schedule_timeline(schedule, today_override, now=now)
    next_runs = next_scheduled_runs(schedule, now=now.replace(tzinfo=None), limit=8)
    pause_state = read_pause_state()
    alert_state = read_battery_alert_state()
    cloud_state = read_growatt_cloud_failure_state()
    sbu_guard = build_sbu_guard_status(min_sbu_return_soc)
    pvoutput_state = read_pvoutput_state()
    hold_state = read_utility_hold_state()
    recent_decisions = [
        row
        for row in read_mode_audit_rows(limit=40, newest_first=True)
        if str(row.get("dry_run", "")).strip().lower() != "true"
    ][:8]
    # build_chart_data compares against naive audit timestamps.
    chart_data = build_chart_data(now=now.replace(tzinfo=None))
    learned_load_w = _learned_discharge_load_w()
    soc_result = resolve_soc(status).as_tuple()
    runtime = _battery_runtime(
        live_metrics,
        soc_result[0] if soc_result else None,
        battery_capacity_wh,
        battery_bms_cutoff_soc,
    )
    sources = extract_dashboard_metric_sources(status)
    data_quality = build_dashboard_data_quality(live_metrics, sources)
    daily_mix = build_dashboard_daily_mix(live_metrics)
    next_action = build_dashboard_next_action(schedule, now=now)
    daily_insights = build_dashboard_daily_insights(live_metrics, metric_history, now=now)
    pv_remaining_kwh = None
    if isinstance(pv_forecast, dict):
        remaining = pv_forecast.get("today_remaining_kwh")
        if isinstance(remaining, (int, float)):
            pv_remaining_kwh = float(remaining)
    risk = build_tonight_risk(
        live_metrics,
        battery_capacity_wh,
        battery_bms_cutoff_soc,
        hours_to_sunrise,
        battery_charge_rate_w,
        auto_topup_target_soc,
        auto_topup_solar_skip_min_margin_minutes,
        auto_topup_headroom_soc,
        hours_to_sunset=hours_to_sunset,
        pv_remaining_kwh=pv_remaining_kwh,
        metric_rows=profile_history,
        now=now,
        tz=resolve_timezone(schedule.get("timezone")),
        recency_weight=auto_topup_recency_blend_weight,
    )
    battery_net_w = _numeric_metric(live_metrics.get("battery_net_w")) or 0.0
    battery_flow_dir = "discharging" if battery_net_w > 0 else ("charging" if battery_net_w < 0 else "standby")
    grid_w = _numeric_metric(live_metrics.get("grid_w")) or 0.0
    if grid_w < 20:
        grid_status_text = "Solar covering entire load" if (_numeric_metric(live_metrics.get("pv_w")) or 0) > 0 else "No meaningful grid draw"
    elif grid_w > 0:
        grid_status_text = f"Drawing {_fmt_w(grid_w)} from grid"
    else:
        grid_status_text = f"Exporting {_fmt_w(abs(grid_w))} to grid"
    energy_outlook = build_dashboard_energy_outlook(
        live_metrics,
        risk,
        pv_forecast,
        threshold_decision,
        hours_to_sunset,
        hours_to_sunrise,
        battery_capacity_wh,
        battery_charge_rate_w,
    )
    home_status = build_dashboard_home_status(
        live_metrics,
        str(live_metrics.get("mode") or ""),
        battery_flow_dir,
        risk,
        next_action,
        now=now,
    )
    solar_capped = _capped_solar_run(metric_history, now)
    recommendations = build_dashboard_recommendations(
        live_metrics,
        "",
        battery_flow_dir,
        risk,
        daily_insights,
        _fmt_w(live_metrics.get("pv_w")),
        grid_status_text,
        energy_outlook=energy_outlook,
        threshold_decision=threshold_decision,
        solar_capped=solar_capped,
    )
    _projected_sunrise = risk.get("projected_sunrise_soc")
    tonight_safe = compute_tonight_safe(
        projected_sunrise_soc=_projected_sunrise if isinstance(_projected_sunrise, (int, float)) else None,
        hours_to_sunset=hours_to_sunset,
        floor_soc=tonight_floor_soc,
        comfortable_soc=tonight_comfortable_soc,
    )
    active_profile = str(schedule.get("active_profile") or "").strip()
    assistant_summary = build_dashboard_assistant_summary(
        home_status,
        daily_insights,
        energy_outlook,
        recommendations,
        data_quality,
    )

    return {
        "schema_version": 1,
        "generated_at": now.isoformat(timespec="seconds"),
        "freshness": {
            "stale_after_minutes": stale_after_minutes,
            "last_successful_growatt_read_at": now.isoformat(timespec="seconds"),
            "last_successful_pvoutput_upload_at": (
                str(pvoutput_state.get("uploaded_at"))
                if isinstance(pvoutput_state, dict) and pvoutput_state.get("uploaded_at")
                else None
            ),
        },
        "live": live_metrics,
        "device": _device_view(status, now=now),
        "sources": sources,
        "quality": {"data": data_quality},
        "insights": {"daily": daily_insights, "daily_mix": daily_mix},
        "planner": {
            "tonight_risk": risk,
            "outlook": energy_outlook,
            "forecast_calibration": energy_outlook.get("forecast_calibration"),
            "tonight_safe": tonight_safe,
            "pv_forecast": _pv_forecast_view(pv_forecast),
            "hours_to_sunrise": hours_to_sunrise,
            "hours_to_sunset": hours_to_sunset,
            "battery_charge_rate_w": battery_charge_rate_w,
            "reserve_floor_soc": battery_bms_cutoff_soc,
            "auto_topup_min_minutes": auto_topup_min_minutes,
            "load_profile": _load_profile_view(profile_history, now, site_tz),
            "solar_capped": (
                {
                    "since": solar_capped["since"].isoformat(timespec="minutes"),
                    "reads": solar_capped["reads"],
                    "peak_w": solar_capped["peak_w"],
                }
                if solar_capped
                else None
            ),
        },
        "supply": _supply_view(metric_history, schedule, now, site_tz),
        "utility_units": _utility_units_view(now, site_tz),
        "assistant": {
            "status": home_status,
            "summary": assistant_summary,
            "recommendations": recommendations,
        },
        "threshold": {
            "value": getattr(threshold_decision, "threshold", None),
            "reason": getattr(threshold_decision, "reason", ""),
            "weather_category": getattr(threshold_decision, "weather_category", ""),
        },
        "automation": {
            "pause": pause_message(pause_state) if pause_state else "active",
            # Strip the internal paused_until_dt datetime helper; paused_until
            # (ISO string) is already present and JSON-serializable.
            "pause_state": {k: v for k, v in pause_state.items() if k != "paused_until_dt"} if pause_state else None,
            "outage_days": outage_mode(),
            "outage_days_source": outage_gate_source(),
            "outage_day_today": today_is_outage_day(),
            "emergency_alert": "active" if alert_state and alert_state.get("active") else "clear",
            "cloud_failure_streak": int(cloud_state.get("count", 0)) if cloud_state else 0,
            "sbu_return_guard": sbu_guard,
            "topup_status": topup_status or {"active": False, "warnings": []},
            "today_override_note": str(today_override.get("note", "")).strip() or "none",
            "today_skipped_jobs": today_override.get("skip", []) if isinstance(today_override.get("skip", []), list) else [],
            "today_skip_all": bool(today_override.get("skip_all")),
            "recent_decisions": recent_decisions,
            "chart_data": chart_data,
            "utility_hold_detail": _utility_hold_detail(hold_state),
            "learned_load_w": learned_load_w,
        },
        "schedule": {
            "timezone": schedule.get("timezone", ""),
            "active_profile": schedule.get("active_profile"),
            "profile_label": str(schedule.get("profile_label") or active_profile or "single schedule"),
            "profile_description": schedule.get("profile_description", ""),
            "profile_outages_text": format_outage_windows(schedule.get("outage_windows") or []),
            "profiles": [
                {
                    "name": name,
                    "label": str(body.get("label") or name),
                    "active": name == active_profile,
                }
                for name, body in (schedule.get("profiles") or {}).items()
            ],
            "outage_days_label": outage_mode_label(schedule=schedule),
            "outages": schedule.get("outage_windows", []),
            "next_action": next_action,
            "today": [
                {"time": t, "job_id": jid, "command": cmd, "status": st}
                for t, jid, cmd, st in today_jobs
            ],
            "timeline": schedule_timeline,
            "upcoming_overrides": [
                {"date": date_str, "note": note, "action": action}
                for date_str, note, action in _upcoming_override_rows(overrides, now.date())
            ],
            "next_runs": [
                {
                    "time": run_at.isoformat(timespec="minutes"),
                    "job_id": str(job.get("id", "")),
                    "name": str(job.get("name", "")),
                    "command": " ".join(schedule_job_tokens(job)),
                }
                for run_at, job in next_runs
            ],
        },
        "grid_status_text": grid_status_text,
        "pvoutput": pvoutput_state,
        "runtime": runtime,
        "history": build_dashboard_history_payload(
            metric_history, now=now, tz=resolve_timezone(schedule.get("timezone"))
        ),
        "energy_history": _build_energy_history_payload(now, live_metrics),
    }


def dashboard_freshness(
    output_path: Path,
    stale_minutes: float,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    if stale_minutes <= 0:
        raise GrowattGuardError("Dashboard stale threshold must be greater than 0 minutes.")

    now = now or utc_now()
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    else:
        now = now.astimezone(dt.timezone.utc)

    if not output_path.exists():
        return {
            "path": str(output_path),
            "exists": False,
            "stale": True,
            "age_seconds": None,
            "modified_at": None,
            "stale_minutes": stale_minutes,
            "reason": "dashboard file does not exist",
        }

    modified_at = dt.datetime.fromtimestamp(output_path.stat().st_mtime, tz=dt.timezone.utc)
    age_seconds = max(0.0, (now - modified_at).total_seconds())
    stale = age_seconds > stale_minutes * 60
    age_text = format_duration(age_seconds)
    return {
        "path": str(output_path),
        "exists": True,
        "stale": stale,
        "age_seconds": age_seconds,
        "modified_at": modified_at.isoformat(),
        "stale_minutes": stale_minutes,
        "reason": (
            f"dashboard file is {age_text} old"
            if stale
            else f"dashboard file is fresh at {age_text} old"
        ),
    }


def _job_fires_between(job: dict[str, Any], start: dt.datetime, end: dt.datetime) -> list[dt.datetime]:
    cron_expr = str(job.get("cron", ""))
    fires: list[dt.datetime] = []
    cursor = start
    while cursor < end:
        if cron_matches(cron_expr, cursor):
            fires.append(cursor)
        cursor += dt.timedelta(minutes=1)
    return fires


def _fire_window_groups(fires: list[dt.datetime]) -> tuple[list[list[dt.datetime]], int]:
    if not fires:
        return [], 0
    intervals = [
        int((later - earlier).total_seconds() / 60)
        for earlier, later in zip(fires, fires[1:])
        if later > earlier
    ]
    cadence = min(intervals) if intervals else 0
    groups: list[list[dt.datetime]] = [[fires[0]]]
    for fire in fires[1:]:
        previous = groups[-1][-1]
        gap_minutes = int((fire - previous).total_seconds() / 60)
        if cadence and gap_minutes <= cadence + 1:
            groups[-1].append(fire)
        else:
            groups.append([fire])
    return groups, cadence


def _format_fire_windows(fires: list[dt.datetime]) -> tuple[str, str]:
    if not fires:
        return "--", ""
    if len(fires) == 1:
        return fires[0].strftime("%H:%M"), "once"

    groups, cadence = _fire_window_groups(fires)

    windows = []
    for group in groups[:2]:
        start = group[0].strftime("%H:%M")
        end = group[-1].strftime("%H:%M")
        windows.append(start if start == end else f"{start}-{end}")
    if len(groups) > 2:
        windows.append(f"+{len(groups) - 2} windows")

    cadence_text = f"every {format_duration_minutes(cadence)}" if cadence else "repeating"
    return ", ".join(windows), cadence_text


def build_dashboard_schedule_timeline(
    schedule: dict[str, Any],
    today_override: dict[str, Any],
    now: dt.datetime | None = None,
) -> list[dict[str, Any]]:
    now = now or dt.datetime.now()
    if now.tzinfo is not None:
        now = now.astimezone().replace(tzinfo=None)
    now = now.replace(second=0, microsecond=0)
    start = dt.datetime.combine(now.date(), dt.time(0, 0))
    end = start + dt.timedelta(days=1)
    skip_all = bool(today_override.get("skip_all", False))
    skip_ids = set(today_override.get("skip", []))
    replace_map = today_override.get("replace") or {}

    entries: list[dict[str, Any]] = []
    for index, job in enumerate(schedule.get("jobs", []), start=1):
        fires = _job_fires_between(job, start, end)
        if not fires:
            continue
        job_id = schedule_job_id(job, index)
        command = " ".join(schedule_job_tokens(job, index))
        name = str(job.get("name", "")).strip() or job_id
        time_label, cadence = _format_fire_windows(fires)
        next_fire = next((fire for fire in fires if fire >= now), None)
        first_fire = fires[0]
        last_fire = fires[-1]
        recurring = len(fires) > 1
        fire_groups, _ = _fire_window_groups(fires)
        active_window = any(group[0] <= now <= group[-1] for group in fire_groups)
        detail_parts = [command]
        if recurring and cadence:
            detail_parts.append(cadence)

        if skip_all or job_id in skip_ids:
            state = "skipped"
            status = "Skipped"
            detail_parts.append("skipped by override")
        elif job_id in replace_map:
            state = "replaced"
            status = "Replaced"
            replacement = " ".join(schedule_job_tokens(replace_map[job_id], 0))
            detail_parts = [f"replacement: {replacement}"]
        elif recurring and active_window:
            state = "monitoring"
            status = "Monitoring"
        elif next_fire is not None:
            state = "upcoming"
            status = "Upcoming"
        else:
            state = "passed"
            status = "Passed"

        entries.append(
            {
                "time": time_label,
                "first_fire": first_fire.isoformat(timespec="minutes"),
                "last_fire": last_fire.isoformat(timespec="minutes"),
                "next_fire": next_fire.isoformat(timespec="minutes") if next_fire else None,
                "job_id": job_id,
                "name": name,
                "command": command,
                "status": status,
                "state": state,
                "detail": " - ".join(detail_parts),
                "recurring": recurring,
            }
        )

    def _entry_sort_key(entry: dict[str, Any]) -> tuple[int, str]:
        next_fire = str(entry.get("next_fire") or "")
        if entry.get("state") in {"monitoring", "upcoming"} and next_fire:
            return (0, next_fire)
        return (1, str(entry.get("first_fire") or ""))

    entries.sort(key=_entry_sort_key)
    for entry in entries:
        if entry.get("state") == "upcoming":
            entry["status"] = "Next"
            entry["state"] = "next"
            break
    return entries


def _today_job_rows(
    schedule: dict[str, Any],
    today_override: dict[str, Any],
    today: dt.date,
) -> list[tuple[str, str, str, str]]:
    skip_all = bool(today_override.get("skip_all", False))
    skip_ids = set(today_override.get("skip", []))
    replace_map = today_override.get("replace") or {}
    start = dt.datetime.combine(today, dt.time(0, 0))
    end = start + dt.timedelta(days=1)
    rows: list[tuple[str, str, str, str]] = []
    for index, job in enumerate(schedule.get("jobs", []), start=1):
        job_id = schedule_job_id(job, index)
        fires = _job_fires_between(job, start, end)
        if not fires:
            continue
        cmd = " ".join(schedule_job_tokens(job, index))
        time_str, cadence = _format_fire_windows(fires)
        if cadence.startswith("every ") and len(fires) > 8:
            time_str = cadence

        if skip_all or job_id in skip_ids:
            status_str = "SKIP"
        elif job_id in replace_map:
            repl_cmd = " ".join(schedule_job_tokens(replace_map[job_id], 0))
            status_str = f"→ {repl_cmd}"
        else:
            status_str = "OK"
        rows.append((time_str, job_id, cmd, status_str))
    return rows


def _upcoming_override_rows(overrides: dict[str, Any], today: dt.date, days: int = 14) -> list[tuple[str, str, str]]:
    rows: list[tuple[str, str, str]] = []
    cutoff = (today + dt.timedelta(days=days)).isoformat()
    today_iso = today.isoformat()
    for date_str in sorted(overrides.get("dates", {})):
        if date_str <= today_iso or date_str > cutoff:
            continue
        override = overrides["dates"][date_str]
        note = str(override.get("note", "")).strip()
        if override.get("skip_all"):
            action = "skip-all"
        else:
            parts: list[str] = []
            skip_ids = override.get("skip", [])
            if skip_ids:
                parts.append(f"skip: {', '.join(skip_ids)}")
            replace_map = override.get("replace") or {}
            if replace_map:
                parts.append(f"replace: {', '.join(replace_map)}")
            action = "; ".join(parts) if parts else "none"
        rows.append((date_str, note, action))
    return rows
