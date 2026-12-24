from __future__ import annotations

import datetime as dt
import html
import http.server
import json
import logging
import socketserver
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Any

from growatt_guard.exceptions import GrowattGuardError
from growatt_guard.outage_days import outage_mode_label
from growatt_guard.notifications import notify_failure, send_discord_message
from growatt_guard.dashboard_assets import DASHBOARD_CSS, DASHBOARD_JS
from growatt_guard.growatt_api import (
    PV_POWER_CHANNELS,
    PV_TODAY_CHANNELS,
    estimate_topup_for_sunrise,
    deep_values,
    detect_unexpected_grid_bypass,
    extract_battery_status,
    extract_channel_metric_sum,
    extract_first_metric,
    extract_soc,
    resolve_soc,
    extract_spf_output_source,
    format_battery_temperature,
    format_duration_minutes,
    load_context,
    parse_number,
)
from growatt_guard.dashboard_metrics import (
    _metric_date,
    _parse_metric_timestamp,
    _series_value,
    _fmt_g,
    _fmt_kwh,
    _fmt_pct,
    _fmt_volts,
    _fmt_w,
    append_dashboard_metric_snapshot,
    build_dashboard_history_payload,
    extract_dashboard_metric_sources,
    extract_dashboard_metrics,
    read_dashboard_metrics_history,
)
from growatt_guard.dashboard_insights import (
    build_dashboard_daily_insights,
    build_dashboard_data_quality,
    build_dashboard_energy_reconciliation,
    build_tonight_risk,
    compute_tonight_safe,
)
from growatt_guard.dashboard_planning import (
    build_dashboard_daily_mix,
    build_dashboard_next_action,
)
from growatt_guard.state import (
    clear_dashboard_stale_alert_state,
    read_dashboard_stale_alert_state,
    write_dashboard_stale_alert_state,
)
from growatt_guard.schedule import (
    cron_matches,
    format_outage_windows,
    next_scheduled_runs,
    schedule_job_id,
    schedule_job_tokens,
    today_schedule_override,
    validate_schedule,
    validate_schedule_overrides,
)
from growatt_guard.dashboard_viewmodel import (
    _today_job_rows,
    _upcoming_override_rows,
    build_dashboard_data_payload,
    build_dashboard_schedule_timeline,
    dashboard_freshness,
)
from growatt_guard.dashboard_render_components import (
    _inline_badge,
    _kv_rows,
    _live_cell,
    _meter,
    _pvoutput_status,
    _render_alerts,
    _render_balance_bar,
    _render_health_rows,
    _render_insight_rows,
    _load_profile_night_text,
    _render_supply_rows,
    _render_utility_units_panel,
    _supply_strip_text,
    _render_recommendations,
    _render_timeline_rows,
    _status_badge_class,
    _tile,
)
from growatt_guard.weather import choose_preserve_threshold, get_pv_forecast, hours_until_next_sunrise
from growatt_guard.paths import DATA_HOME


BASE_DIR = DATA_HOME
LOG_DIR = BASE_DIR / "logs"
DASHBOARD_FILE = BASE_DIR / "dashboard.html"
DASHBOARD_JSON_FILE = BASE_DIR / "dashboard.json"
DASHBOARD_METRICS_FILE = LOG_DIR / "dashboard_metrics.jsonl"
DASHBOARD_METRICS_RETENTION_DAYS = 8
MIN_DASHBOARD_REFRESH_MINUTES = 5

PV_POWER_KEYS = ("ppv", "ppvText", "pPv", "pvPower")
PV_TODAY_KEYS = ("epvToday", "ePvToday", "epvTodayTotal")
PV_TOTAL_KEYS = ("epvTotalText", "ePvTotalText", "eTotalText", "epvTotal", "ePvTotal", "eTotal")
LOAD_POWER_KEYS = ("outPutPower", "outPutPower1", "activePower", "outPower")
LOAD_TODAY_KEYS = (
    "eLoadToday", "eLoadTodayText", "eloadToday", "eConsumptionToday",
    "consumptionToday", "useEnergyToday", "useEnergyTodayText",
    "eopDischrToday", "eopDischrTodayText",
)
GRID_POWER_KEYS = (
    "pGrid", "pGridText", "gridPower", "pImport", "pImportText",
    "pAcInput", "pAcInPut", "pacToUser", "pToUser",
)
GRID_TODAY_KEYS = (
    "eGridToday", "eGridTodayText", "eToUserToday", "eToUserTodayText",
    "eImportToday", "eImportTodayText", "eAcChargeToday", "eacChargeToday",
    "eGridChargeToday", "eGridChargeTodayText", "eGridImportToday",
    "eGridImportTodayText", "eBuyToday", "eBuyTodayText",
)
CHARGE_POWER_KEYS = ("pCharge", "pChargeText", "chargePower")
DISCHARGE_POWER_KEYS = ("pDischarge", "pDischargeText", "dischargePower")
CHARGE_TODAY_KEYS = ("eChargeToday", "eChargeTodayText", "eacChargeToday", "eAcChargeToday")
DISCHARGE_TODAY_KEYS = ("eDischargeToday", "eDischargeTodayText")
LOAD_PERCENT_KEYS = ("loadPercent", "loadPercent1")
BATTERY_VOLTAGE_KEYS = ("vBat", "vBat1", "vbat")


def esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "unknown"
    seconds = max(0, int(seconds))
    if seconds < 60:
        unit = "second" if seconds == 1 else "seconds"
        return f"{seconds} {unit}"
    minutes = seconds // 60
    if minutes < 60:
        unit = "minute" if minutes == 1 else "minutes"
        return f"{minutes} {unit}"
    hours = minutes // 60
    remaining_minutes = minutes % 60
    unit = "hour" if hours == 1 else "hours"
    if remaining_minutes == 0:
        return f"{hours} {unit}"
    return f"{hours} {unit} {remaining_minutes} minutes"


def _fmt_kwh_day(value: Any) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{float(value):.1f} kWh"
    return "—"


def _fmt_pct_whole(value: Any) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f"{float(value):.0f}%"
    return "—"


def _fmt_day_record(record: Any) -> str:
    if not isinstance(record, dict) or not record.get("date"):
        return "—"
    kwh = record.get("kwh")
    if not isinstance(kwh, (int, float)) or isinstance(kwh, bool):
        return "—"
    return f"{record['date']} ({float(kwh):.1f} kWh)"


def _render_energy_rankings_panel(rankings: Any) -> str:
    if not isinstance(rankings, dict):
        return ""
    months = rankings.get("months") or []
    if not months:
        return ""
    avg = rankings.get("averages") or {}
    rec = rankings.get("records") or {}
    esc = html.escape

    best_m = rec.get("best_solar_month")
    worst_m = rec.get("worst_solar_month")
    solar_sub_parts: list[str] = []
    if isinstance(best_m, dict):
        solar_sub_parts.append(f"Best {best_m['month']} ({float(best_m['kwh_per_day']):.1f}/d)")
    if isinstance(worst_m, dict):
        solar_sub_parts.append(f"Worst {worst_m['month']} ({float(worst_m['kwh_per_day']):.1f}/d)")
    solar_sub = " · ".join(solar_sub_parts)

    wkday = avg.get("weekday_load_per_day_kwh")
    wkend = avg.get("weekend_load_per_day_kwh")
    load_sub_parts: list[str] = []
    if isinstance(wkday, (int, float)):
        load_sub_parts.append(f"Weekday {float(wkday):.1f}/d")
    if isinstance(wkend, (int, float)):
        load_sub_parts.append(f"Weekend {float(wkend):.1f}/d")
    load_sub = " · ".join(load_sub_parts)

    util_sub_parts: list[str] = []
    share = avg.get("solar_share_pct")
    if isinstance(share, (int, float)):
        util_sub_parts.append(f"{float(share):.0f}% solar share")
    days_count = avg.get("days")
    if isinstance(days_count, int) and days_count > 0:
        util_sub_parts.append(f"{days_count} finalized days")
    util_sub = " · ".join(util_sub_parts)

    month_rows_html: list[str] = []
    for idx, m in enumerate(months, start=1):
        month_label = str(m.get("month", ""))
        mtd_tag = "" if m.get("complete", True) else ' <span class="muted small">(MTD)</span>'
        s_day = m.get("solar_per_day_kwh")
        l_day = m.get("load_per_day_kwh")
        u_day = m.get("utility_per_day_kwh")
        s_attr = f"{float(s_day):.2f}" if isinstance(s_day, (int, float)) else ""
        l_attr = f"{float(l_day):.2f}" if isinstance(l_day, (int, float)) else ""
        u_attr = f"{float(u_day):.2f}" if isinstance(u_day, (int, float)) else ""
        share_val = m.get("solar_share_pct")
        if isinstance(share_val, (int, float)) and not isinstance(share_val, bool):
            clamped_share = max(0.0, min(100.0, float(share_val)))
            share_cell = (
                f'<span class="share-cell">'
                f'<span class="share-bar" aria-hidden="true"><i style="width:{clamped_share:.0f}%"></i></span>'
                f'<span>{clamped_share:.0f}%</span></span>'
            )
        else:
            share_cell = "—"
        month_rows_html.append(
            f'<tr data-month="{esc(month_label)}" data-solar="{s_attr}" '
            f'data-load="{l_attr}" data-utility="{u_attr}">'
            f'<td class="t" data-rank-num>{idx}</td>'
            f'<td class="v">{esc(month_label)}{mtd_tag}</td>'
            f'<td class="r">{int(m.get("days") or 0)}</td>'
            f'<td class="r">{esc(_fmt_kwh_day(s_day))}</td>'
            f'<td class="r">{esc(_fmt_kwh_day(l_day))}</td>'
            f'<td class="r">{esc(_fmt_kwh_day(u_day))}</td>'
            f'<td class="r">{share_cell}</td>'
            f"</tr>"
        )

    record_cards: list[str] = []
    if rec.get("best_solar_day") or rec.get("worst_solar_day"):
        record_cards.append(
            f'<div class="trend-stat">'
            f'<span class="trend-stat-label">Best Solar Day</span>'
            f'<b class="trend-stat-value">{esc(_fmt_day_record(rec.get("best_solar_day")))}</b>'
            f'<span class="trend-stat-sub">Worst: {esc(_fmt_day_record(rec.get("worst_solar_day")))}</span>'
            f'</div>'
        )
    if rec.get("highest_load_day") or rec.get("lowest_load_day"):
        record_cards.append(
            f'<div class="trend-stat">'
            f'<span class="trend-stat-label">Highest Load Day</span>'
            f'<b class="trend-stat-value">{esc(_fmt_day_record(rec.get("highest_load_day")))}</b>'
            f'<span class="trend-stat-sub">Lowest: {esc(_fmt_day_record(rec.get("lowest_load_day")))}</span>'
            f'</div>'
        )
    if rec.get("lowest_utility_day") or rec.get("highest_utility_day"):
        record_cards.append(
            f'<div class="trend-stat">'
            f'<span class="trend-stat-label">Lowest Utility Day</span>'
            f'<b class="trend-stat-value">{esc(_fmt_day_record(rec.get("lowest_utility_day")))}</b>'
            f'<span class="trend-stat-sub">Highest: {esc(_fmt_day_record(rec.get("highest_utility_day")))}</span>'
            f'</div>'
        )
    records_block = (
        f'<div class="trend-summary"><div class="trend-summary-grid">{"".join(record_cards)}</div></div>'
        if record_cards
        else ""
    )

    return f"""      <article class="panel" id="energy-rankings">
        <div class="eyebrow">
          <h2>History &amp; Rankings</h2>
          <div class="segmented" role="group" aria-label="Sort monthly rankings">
            <button type="button" data-rank-sort="solar" aria-pressed="true">Best Solar</button>
            <button type="button" data-rank-sort="utility" aria-pressed="false">Most Utility</button>
            <button type="button" data-rank-sort="load" aria-pressed="false">Highest Load</button>
            <button type="button" data-rank-sort="month" aria-pressed="false">Chronological</button>
          </div>
        </div>
        <div class="trend-summary-grid">
          <div class="trend-stat">
            <span class="trend-stat-label">Solar / Day</span>
            <b class="trend-stat-value">{esc(_fmt_kwh_day(avg.get("solar_per_day_kwh")))}</b>
            <span class="trend-stat-sub">{esc(solar_sub)}</span>
          </div>
          <div class="trend-stat">
            <span class="trend-stat-label">Load / Day</span>
            <b class="trend-stat-value">{esc(_fmt_kwh_day(avg.get("load_per_day_kwh")))}</b>
            <span class="trend-stat-sub">{esc(load_sub)}</span>
          </div>
          <div class="trend-stat">
            <span class="trend-stat-label">Utility / Day</span>
            <b class="trend-stat-value">{esc(_fmt_kwh_day(avg.get("utility_per_day_kwh")))}</b>
            <span class="trend-stat-sub">{esc(util_sub)}</span>
          </div>
        </div>
        <div class="table-wrap"><table>
          <thead><tr>
            <th>#</th><th>Month</th><th class="r">Days</th>
            <th class="r">Solar / Day</th><th class="r">Load / Day</th>
            <th class="r">Utility / Day</th><th class="r">Solar %</th>
          </tr></thead>
          <tbody id="energy-rankings-body">{"".join(month_rows_html)}</tbody>
        </table></div>
        {records_block}
        <p class="muted small">Daily averages from finalized ledger days; partial current month is marked MTD.</p>
      </article>"""


def build_dashboard_html(dashboard_data: dict[str, Any]) -> str:
    """Render the dashboard from the view-model payload alone.

    Every reading, state file, schedule detail and config value the page shows
    arrives through ``build_dashboard_data_payload``; the renderer only formats.
    """
    generated_at_iso = str(dashboard_data["generated_at"])
    generated_at = dt.datetime.fromisoformat(generated_at_iso)
    now = generated_at.replace(tzinfo=None)
    live_metrics = dict(dashboard_data["live"])
    history_payload = dashboard_data["history"]
    metric_history_json = json.dumps(history_payload)
    device = dashboard_data["device"]
    planner = dashboard_data["planner"]
    schedule_view = dashboard_data["schedule"]
    automation = dashboard_data["automation"]
    threshold = dashboard_data["threshold"]
    soc_value = device.get("soc")
    # Keep the primary SOC label short so glance/ring cards stay compact.
    # Surface BMS disagreement in muted context, not the hero value.
    soc_note = ""
    if soc_value is not None:
        soc = f"{soc_value:g}%"
        if device.get("soc_bms") is not None:
            soc_note = f"BMS {device['soc_bms']:g}%"
    else:
        soc = "Not found"
    output_source = device.get("output_source")
    mode = f"{output_source['label']} [{output_source['code']}]" if output_source else "Not found"
    bypass_detected = bool(device["bypass"]["detected"])
    bypass_reason = str(device["bypass"].get("reason") or "")
    bat_status = str(device.get("battery_status") or "") or "—"
    _n = device.get("load_percent")
    load_pct = f"{_n:.0f}%" if _n is not None else "—"
    runtime = dashboard_data["runtime"]
    est_runtime = runtime["display"]
    runtime_note = runtime["note"]
    _vbat_n = device.get("battery_voltage")
    vbat = f"{_vbat_n:g} V" if _vbat_n is not None else "—"
    battery_temp = str(device.get("battery_temperature") or "—")
    hours_to_sunrise = planner.get("hours_to_sunrise")
    sunrise_display = "—"
    if hours_to_sunrise is not None and hours_to_sunrise > 0:
        sunrise_display = format_duration_minutes(hours_to_sunrise * 60)
    battery_bms_cutoff_soc = float(planner.get("reserve_floor_soc") or 0.0)
    battery_charge_rate_w = float(planner.get("battery_charge_rate_w") or 0.0)
    auto_topup_min_minutes = float(planner.get("auto_topup_min_minutes") or 0.0)
    pv_forecast = planner.get("pv_forecast")
    pause_state = automation.get("pause_state")
    pause = str(automation["pause"])
    outage = str(schedule_view.get("outage_days_label") or "")
    profile = str(schedule_view.get("active_profile") or "").strip()
    profile_label = str(schedule_view.get("profile_label") or profile or "single schedule")
    profile_description = str(schedule_view.get("profile_description") or "").strip()
    profile_outages = str(schedule_view.get("profile_outages_text") or "")
    profile_buttons_html = "".join(
        f'<button type="button" class="pill profile-button" '
        f'data-profile="{esc(item["name"])}"{" disabled" if item["active"] else ""}>'
        f'{esc(item["label"] + (" · active" if item["active"] else ""))}</button>'
        for item in schedule_view.get("profiles") or []
    )
    profile_line = f"Outage days: {outage}" + (f" · Profile: {profile}" if profile else "")
    alert = str(automation["emergency_alert"])
    cloud_streak = int(automation.get("cloud_failure_streak") or 0)
    override_note = str(automation.get("today_override_note") or "none")
    skipped = ", ".join(automation.get("today_skipped_jobs") or [])
    last_actions = automation["recent_decisions"]
    sbu_guard = automation["sbu_return_guard"]
    topup_status = automation.get("topup_status") or {"active": False}
    next_action = schedule_view["next_action"]
    stale_minutes_text = f"{dashboard_data['freshness']['stale_after_minutes']:g}"

    schedule_timeline = schedule_view["timeline"]
    upcoming_overrides = schedule_view.get("upcoming_overrides") or []
    chart_data_json = json.dumps(dashboard_data["automation"]["chart_data"])
    energy_history = dashboard_data.get("energy_history") or {}
    energy_history_json = json.dumps(energy_history)
    pv_power_display = _fmt_w(live_metrics.get("pv_w"))
    grid_power_display = _fmt_w(live_metrics.get("grid_w"))
    load_power_display = _fmt_w(live_metrics.get("load_w"))
    battery_flow_display = _fmt_w(abs(live_metrics["battery_net_w"])) if live_metrics.get("battery_net_w") is not None else "--"
    battery_flow_dir = (
        "discharging"
        if (live_metrics.get("battery_net_w") or 0) > 0
        else ("charging" if (live_metrics.get("battery_net_w") or 0) < 0 else "standby")
    )
    pv_today_display = _fmt_kwh(live_metrics.get("pv_today_kwh"))
    charge_today_display = _fmt_kwh(live_metrics.get("charge_today_kwh"))
    discharge_today_display = _fmt_kwh(live_metrics.get("discharge_today_kwh"))
    load_today_display = _fmt_kwh(live_metrics.get("load_today_kwh"))
    grid_today_display = _fmt_kwh(live_metrics.get("grid_today_kwh"))
    pv_total_text = str(live_metrics.get("pv_total") or "").strip()
    tonight_risk = dashboard_data["planner"]["tonight_risk"]
    tonight_badge_class = _status_badge_class(str(tonight_risk.get("level", "unknown")))
    tonight_title = str(tonight_risk.get("title", "Unknown"))
    tonight_detail = str(tonight_risk.get("detail", ""))
    tonight_projection = tonight_risk.get("projected_sunrise_soc")
    tonight_projection_display = _fmt_pct(tonight_projection if isinstance(tonight_projection, (int, float)) else None)
    tonight_topup = tonight_risk.get("topup_minutes")
    tonight_topup_display = (
        format_duration_minutes(float(tonight_topup))
        if isinstance(tonight_topup, (int, float)) and tonight_topup > 0
        else ("not needed" if tonight_topup == 0 else "--")
    )
    # One top-up estimate for the whole page: the planner's, not a second one
    # computed here from a different load and horizon.
    topup_sunrise_display = tonight_topup_display
    if (
        isinstance(tonight_topup, (int, float))
        and 0 < tonight_topup < auto_topup_min_minutes
    ):
        topup_sunrise_display = (
            f"{format_duration_minutes(tonight_topup)}"
            f" · skip (<{format_duration_minutes(auto_topup_min_minutes)})"
        )

    # Tonight Safe headline (only shown after evening cutoff).
    tonight_safe = planner.get("tonight_safe") or {}
    tonight_safe_alert: tuple[str, str, str] | None = None
    if tonight_safe.get("show"):
        _ts_level = tonight_safe.get("level", "watch")
        _ts_badge = "badge-fail" if _ts_level == "danger" else ("badge-ok" if _ts_level == "ok" else "badge-warn")
        tonight_safe_alert = (
            _ts_badge,
            str(tonight_safe.get("headline", "")) or "Tonight",
            " ".join(
                part
                for part in (str(tonight_safe.get("subtext", "")), str(tonight_safe.get("reason", "")))
                if part
            ),
        )

    # Utility hold status (shown when owned/adopted hold is active).
    utility_hold_detail = str(dashboard_data["automation"].get("utility_hold_detail") or "")

    soc_gauge_value = max(0.0, min(100.0, float(soc_value))) if isinstance(soc_value, (int, float)) else 0.0
    if isinstance(soc_value, (int, float)) and soc_value < battery_bms_cutoff_soc + 5:
        soc_health = "Critical"
        soc_health_class = "badge-fail"
    elif isinstance(soc_value, (int, float)) and soc_value < 50:
        soc_health = "Watch"
        soc_health_class = "badge-warn"
    elif isinstance(soc_value, (int, float)):
        soc_health = "Ready"
        soc_health_class = "badge-ok"
    else:
        soc_health = "Unknown"
        soc_health_class = "badge-warn"

    def _ratio(numerator: Any, denominator: Any) -> float | None:
        if not isinstance(numerator, (int, float)) or not isinstance(denominator, (int, float)):
            return None
        if denominator <= 0:
            return None
        return max(0.0, numerator / denominator * 100.0)

    pv_cover = _ratio(live_metrics.get("pv_w"), live_metrics.get("load_w"))
    pv_cover_display = f"{pv_cover:.0f}%" if pv_cover is not None else "--"
    mode_badge_class = "badge-warn" if "utility" in mode.lower() else ("badge-ok" if "sbu" in mode.lower() else "badge-warn")
    bypass_badge_class = "badge-fail" if bypass_detected else "badge-ok"
    bypass_badge_label = "Detected" if bypass_detected else "Clear"
    bypass_status_detail = bypass_reason or "No grid bypass detected"
    grid_status_text = str(dashboard_data["grid_status_text"])

    if battery_flow_dir == "charging":
        battery_context = f"Charging · {soc_health}"
    elif battery_flow_dir == "discharging":
        battery_context = f"Discharging · {soc_health}"
    else:
        battery_context = f"Idle · {soc_health}"
    if soc_note:
        battery_context = f"{battery_context} · {soc_note}"
    metric_sources = dashboard_data["sources"]
    data_quality = dashboard_data["quality"]["data"]
    daily_insights = dashboard_data["insights"]["daily"]
    energy_outlook = dashboard_data["planner"]["outlook"]
    threshold_display = _fmt_g(threshold.get("value"), "%")
    threshold_reason = str(threshold.get("reason") or "Weather signal is unavailable.")
    home_status = dashboard_data["assistant"]["status"]
    recommendations = dashboard_data["assistant"]["recommendations"]

    _tmr_value = energy_outlook.get("tomorrow_kwh")
    _tmr_str = _fmt_kwh(_tmr_value)
    _rem_str = _fmt_kwh(energy_outlook.get("today_remaining_kwh"))
    _sunset_str = _fmt_pct(energy_outlook.get("projected_sunset_soc"))
    _sunrise_str = _fmt_pct(energy_outlook.get("projected_sunrise_soc"))
    _grid_forecast_str = _fmt_kwh(energy_outlook.get("expected_grid_kwh"))
    _sunrise_basis_str = str(energy_outlook.get("sunrise_basis") or "Waiting for load history")
    _sunrise_note_str = str(energy_outlook.get("sunrise_note") or "Estimate improves with more history.")
    _topup_minutes = energy_outlook.get("topup_minutes")
    _topup_duration_str = (
        format_duration_minutes(float(_topup_minutes))
        if isinstance(_topup_minutes, (int, float)) and _topup_minutes > 0
        else ("not needed" if _topup_minutes == 0 else "--")
    )
    _weather_str = str(energy_outlook.get("weather", "not configured"))
    _weather_short_str = _weather_str.split(" (", 1)[0]
    _weather_reason_str = threshold_reason
    _tomorrow_pv_detail = "Open-Meteo estimate; actual output can be lower in local rain/cloud."
    _calibration = pv_forecast.get("calibration") if pv_forecast else None
    _calibration_value = "Learning"
    _calibration_detail = "Collecting five completed rainy/cloudy forecast days."
    if isinstance(_calibration, dict):
        _calibration_samples = int(_calibration.get("rainy_sample_count") or 0)
        _calibration_error = _calibration.get("rainy_mean_absolute_error_kwh")
        _calibration_confidence = str(_calibration.get("confidence") or "learning").title()
        _calibration_value = f"{_calibration_confidence} ({_calibration_samples}d)"
        _calibration_detail = str(_calibration.get("recommendation") or _calibration_detail)
        if _calibration_samples > 0 and isinstance(_calibration_error, (int, float)):
            _tomorrow_pv_detail += (
                f" Rain calibration: {_calibration_samples} comparable completed days, "
                f"{_fmt_kwh(float(_calibration_error))} mean absolute error."
            )
        else:
            _tomorrow_pv_detail += " Rain calibration is collecting comparable completed days."
    _weather_adjusted_label = ""
    if pv_forecast and pv_forecast.get("weather_adjusted"):
        _base_tmr = pv_forecast.get("base_tomorrow_kwh")
        _factor = pv_forecast.get("weather_adjustment_factor")
        _factor_pct = f"{float(_factor) * 100:.0f}%" if isinstance(_factor, (int, float)) else "conservative"
        _factor_source = str(pv_forecast.get("weather_adjustment_source") or "rainy/cloudy")
        _tmr_cat = str(pv_forecast.get("tomorrow_weather_category") or "").strip().lower()
        _weather_adjusted_label = (
            "Sunny-calibrated"
            if _tmr_cat == "sunny"
            else ("Calibrated" if _tmr_cat == "normal" else "Rain-adjusted")
        )
        _condition_bits: list[str] = []
        _tomorrow_cloud = pv_forecast.get("tomorrow_cloud_cover")
        _tomorrow_rain = pv_forecast.get("tomorrow_precipitation_mm")
        if isinstance(_tomorrow_cloud, (int, float)):
            _condition_bits.append(f"{float(_tomorrow_cloud):.0f}% cloud")
        if isinstance(_tomorrow_rain, (int, float)):
            _condition_bits.append(f"{float(_tomorrow_rain):g} mm rain")
        _conditions = f" Forecast: {', '.join(_condition_bits)}." if _condition_bits else ""
        _tomorrow_pv_detail = (
            f"{_weather_adjusted_label} from {_fmt_kwh(_base_tmr)} using a {_factor_pct} {_factor_source} factor."
            f"{_conditions}"
        )
    _kwp = pv_forecast.get("panel_kwp", 0) if pv_forecast else 0
    _weather_category = str(threshold.get("weather_category") or "").strip().lower()
    _has_weather_signal = _weather_category not in {"", "disabled", "unavailable", "not configured", "unknown"}
    if isinstance(_kwp, (int, float)) and _kwp > 0:
        _forecast_source = _tomorrow_pv_detail + f" {_fmt_g(float(_kwp))} kWp system."
        _forecast_short_str = _weather_adjusted_label or "Open-Meteo estimate"
    elif _has_weather_signal:
        _forecast_source = "Set PANEL_KWP to convert Open-Meteo irradiance into PV kWh."
        _forecast_short_str = "Needs PANEL_KWP"
    else:
        _forecast_source = "Set PANEL_KWP plus WEATHER_LAT/WEATHER_LON to enable PV kWh forecasts."
        _forecast_short_str = "Needs forecast setup"
    active_topup_detail = (
        f"{topup_status.get('ownership', 'unknown')} ownership; "
        f"elapsed {topup_status.get('elapsed_minutes', '--')} min; "
        f"projected {topup_status.get('projected_completion', topup_status.get('max_expiry', '--'))}. "
        + (" ".join(topup_status.get("warnings", [])) or "Completion monitoring healthy.")
        if topup_status.get("active") else "No persisted Utility hold."
    )
    _today_rem_detail = "Expected generation from now until sunset."
    if pv_forecast and pv_forecast.get("today_weather_adjusted"):
        _today_base_rem = pv_forecast.get("base_today_remaining_kwh")
        _today_factor = pv_forecast.get("today_weather_adjustment_factor")
        _today_factor_pct = (
            f"{float(_today_factor) * 100:.0f}%"
            if isinstance(_today_factor, (int, float))
            else "calibrated"
        )
        _today_cat = str(pv_forecast.get("today_weather_category") or "").strip().lower()
        _today_adj_label = (
            "Sunny-calibrated"
            if _today_cat == "sunny"
            else ("Calibrated" if _today_cat == "normal" else "Rain-adjusted")
        )
        if isinstance(_today_base_rem, (int, float)):
            _today_rem_detail = (
                f"{_today_adj_label} from {_fmt_kwh(_today_base_rem)} ({_today_factor_pct}); "
                "expected generation from now until sunset."
            )
    energy_outlook_view = {
        "confidence": str(energy_outlook.get("confidence", "Learning")),
        "cards": [
            ("Tomorrow PV", _tmr_str, _forecast_source),
            ("Today Remaining", _rem_str, _today_rem_detail),
            ("Battery at Sunset", _sunset_str, "Current-flow estimate; improves with more history."),
            ("Battery at Sunrise", _sunrise_str, f"Estimate basis: {_sunrise_basis_str}. {_sunrise_note_str}"),
            ("Expected Grid Top-up", _grid_forecast_str, f"Top-up duration: {_topup_duration_str} from charge-rate config."),
            ("Weather Impact", _weather_str, _weather_reason_str),
            ("Forecast Calibration", _calibration_value, _calibration_detail),
            (
                "SBU Return Guard",
                f"{sbu_guard['minimum_soc']:g}% {sbu_guard['state']}",
                str(sbu_guard["detail"]),
            ),
            (
                "Active Top-up",
                (
                    f"{topup_status.get('current_soc', '--')}% → {topup_status.get('target_soc', 'time')}"
                    if topup_status.get("active") else "None"
                ),
                active_topup_detail,
            ),
        ],
    }
    quality_badge_class = _status_badge_class(str(data_quality.get("level", "unknown")))
    quality_title = str(data_quality.get("title", "Unknown"))
    quality_score = data_quality.get("score")
    quality_items = data_quality.get("items", [])
    quality_detail = (
        str(quality_items[0])
        if isinstance(quality_items, list) and quality_items
        else "Data quality could not be calculated."
    )
    quality_display = (
        f"{quality_title} {quality_score}%"
        if isinstance(quality_score, (int, float))
        else quality_title
    )
    reserve_target_display = _fmt_pct(energy_outlook.get("reserve_target_soc"))
    battery_charge_rate_display = _fmt_w(battery_charge_rate_w) if battery_charge_rate_w > 0 else "--"
    reserve_floor_display = _fmt_pct(battery_bms_cutoff_soc)
    battery_power_label = battery_flow_dir.capitalize()
    next_action_relative = str(next_action.get("relative") or "none")
    next_action_title = str(next_action.get("title") or "No upcoming jobs")
    next_action_detail = str(next_action.get("detail") or "No scheduled jobs found.")

    def _json_for_script(payload: Any) -> str:
        return json.dumps(payload).replace("</", "<\\/")

    # ---- Now tab: attention rows, shown only when they apply -------------
    emergency_badge_class = "badge-fail" if alert == "active" else "badge-ok"
    cloud_badge_class = "badge-warn" if cloud_streak else "badge-ok"
    guard_badge_class = "badge-fail" if sbu_guard["state"] == "misconfigured" else (
        "badge-warn" if sbu_guard["state"] in {"disabled", "blocked_hold"} else "badge-ok"
    )
    topup_badge_class = "badge-fail" if topup_status.get("warnings") else (
        "badge-warn" if topup_status.get("active") else "badge-ok"
    )
    dashboard_health_ok = alert == "clear" and cloud_streak == 0 and sbu_guard["state"] != "misconfigured"
    alerts: list[tuple[str, str, str]] = []
    if automation.get("today_skip_all"):
        alerts.append((
            "badge-warn",
            "Automation skipped",
            "All automation jobs are skipped today" + (f" — {override_note}" if override_note != "none" else ""),
        ))
    if bypass_detected:
        alerts.append(("badge-fail", "Grid bypass", bypass_status_detail))
    if alert == "active":
        alerts.append(("badge-fail", "Emergency battery alert", "Battery SOC is at or below the emergency threshold."))
    if sbu_guard["state"] == "misconfigured":
        alerts.append(("badge-fail", "SBU return guard", str(sbu_guard["detail"])))
    if pause_state:
        alerts.append(("badge-warn", "Automation paused", pause))
    if cloud_streak:
        alerts.append(("badge-warn", "Growatt cloud", f"{cloud_streak} consecutive failed Growatt reads."))
    if utility_hold_detail or topup_status.get("active"):
        alerts.append((topup_badge_class, "Top-up running", utility_hold_detail or active_topup_detail))
    if tonight_safe_alert is not None:
        alerts.append(tonight_safe_alert)
    solar_capped = dashboard_data["planner"].get("solar_capped") or {}
    if solar_capped:
        capped_since = None
        try:
            capped_since = dt.datetime.fromisoformat(str(solar_capped.get("since")))
        except ValueError:
            capped_since = None
        capped_peak = solar_capped.get("peak_w")
        capped_detail = "Battery is full and PV is pinned to the house load, so nothing above load is being stored"
        if capped_since:
            capped_detail += f" since {capped_since:%H:%M}"
        if isinstance(capped_peak, (int, float)) and capped_peak > 0:
            capped_detail += f"; today peaked at {_fmt_w(capped_peak)}"
        alerts.append(("badge-warn", "Solar surplus", capped_detail + ". Move flexible loads into this window."))
    alerts_html = _render_alerts(alerts)

    tonight_needs_topup = isinstance(tonight_topup, (int, float)) and tonight_topup > 0
    if str(tonight_risk.get("projection_kind") or "") == "pending":
        tonight_topup_sub = "waits for the day's remaining PV"
    elif tonight_needs_topup:
        tonight_topup_sub = "of grid charging needed"
    else:
        tonight_topup_sub = "projected from tonight's load"
    attention_html = (
        (_inline_badge("Top-up needed tonight", tonight_badge_class) if tonight_needs_topup else "")
        + _inline_badge("Systems OK" if dashboard_health_ok else "Needs attention", "badge-ok" if dashboard_health_ok else "badge-warn")
    )

    # ---- Now tab: live band and answer tiles ------------------------------
    live_band_html = "\n".join(
        [
            _live_cell("solar", "Solar Now", pv_power_display, f"Live load cover {pv_cover_display}"),
            _live_cell("load", "Load Now", load_power_display, f"{load_pct} of inverter capacity"),
            _live_cell("grid", "Grid Import Now", grid_power_display, f"{grid_status_text} · Bypass: {bypass_badge_label}"),
            _live_cell(
                "battery",
                "Battery Now",
                battery_flow_display,
                battery_power_label + (f" · {soc_note}" if soc_note else ""),
            ),
        ]
    )

    def _num(value: Any) -> float | None:
        return float(value) if isinstance(value, (int, float)) else None

    pv_insight = next(
        (
            item
            for item in daily_insights.get("items", [])
            if isinstance(item, dict) and item.get("key") == "pv_today_kwh"
        ),
        None,
    )
    pv_today_value = _num(live_metrics.get("pv_today_kwh"))
    pv_baseline = _num(pv_insight.get("baseline")) if pv_insight else None
    solar_meter_html = ""
    if pv_today_value is not None and pv_baseline is not None and pv_baseline > 0:
        _solar_scale = max(pv_today_value, pv_baseline) * 1.15
        solar_meter_html = _meter(
            pv_today_value / _solar_scale * 100,
            "solar",
            pv_baseline / _solar_scale * 100,
            f"usual by now {_fmt_kwh(pv_baseline)}",
        )
    if pv_insight:
        solar_badge = (str(pv_insight.get("title", "Learning")), _status_badge_class(str(pv_insight.get("level", "unknown"))))
    else:
        solar_badge = ("Active", "badge-ok") if (live_metrics.get("pv_w") or 0) >= 20 else ("Low", "badge-neutral")
    solar_tile = _tile(
        "tile-solar",
        "Solar Today",
        pv_today_display,
        "generated so far",
        solar_badge[0],
        solar_badge[1],
        solar_meter_html,
        [
            ("Today Remaining", _rem_str),
            ("Tomorrow PV", _tmr_str),
            ("Forecast", _forecast_short_str),
        ],
    )
    battery_tile = _tile(
        "tile-battery",
        "Battery",
        soc,
        est_runtime if est_runtime != "—" else battery_power_label,
        soc_health,
        soc_health_class,
        _meter(
            soc_gauge_value if soc_value is not None else None,
            "battery",
            battery_bms_cutoff_soc,
            f"floor {reserve_floor_display}",
        ),
        [
            ("Charged / discharged today", f"{charge_today_display} / {discharge_today_display}"),
            ("Battery Voltage", vbat),
            ("Battery Temperature", battery_temp),
        ],
        note=runtime_note,
    )
    reserve_target_value = _num(energy_outlook.get("reserve_target_soc"))
    topup_tile = _tile(
        "tile-topup",
        "Top-up Tonight",
        tonight_topup_display,
        tonight_topup_sub,
        tonight_title,
        tonight_badge_class,
        _meter(
            _num(tonight_projection),
            "ok" if tonight_badge_class == "badge-ok" else ("warn" if tonight_badge_class == "badge-warn" else "fail"),
            reserve_target_value,
            f"target {reserve_target_display} at sunrise",
        ),
        [
            ("Without a top-up", f"{_sunset_str} at sunset → {tonight_projection_display} at sunrise"),
            ("Topup to Sunrise", topup_sunrise_display),
            ("Sunrise In", sunrise_display),
        ],
    )

    # ---- Energy tab ----------------------------------------------------------
    energy_rankings_html = _render_energy_rankings_panel(energy_history.get("rankings"))
    balance_html = _render_balance_bar(
        "Where energy came from",
        [
            ("solar", "PV Today", _num(live_metrics.get("pv_today_kwh"))),
            ("grid", "Grid Import Today", _num(live_metrics.get("grid_today_kwh"))),
            ("neutral", "Battery Discharge Today", _num(live_metrics.get("discharge_today_kwh"))),
        ],
    ) + _render_balance_bar(
        "Where energy went",
        [
            ("load", "Load Today", _num(live_metrics.get("load_today_kwh"))),
            ("battery", "Battery Charge Today", _num(live_metrics.get("charge_today_kwh"))),
        ],
    )
    insight_rows_html = _render_insight_rows(daily_insights.get("items", []))
    outlook_rows = list(energy_outlook_view["cards"]) + [
        ("Tonight Risk Basis", tonight_title, tonight_detail),
        ("Preserve Threshold", threshold_display, threshold_reason),
    ]
    if pv_total_text:
        outlook_rows.append(("PV Lifetime", pv_total_text, "Total production reported by Growatt."))
    outlook_rows_html = "\n".join(
        f'<tr><td class="health-label">{esc(label)}</td><td class="v">{esc(value)}</td><td class="muted">{esc(detail)}</td></tr>'
        for label, value, detail in outlook_rows
    )
    forecast_recent = _calibration.get("recent") if isinstance(_calibration, dict) else None
    forecast_history_json = _json_for_script(forecast_recent if isinstance(forecast_recent, list) else [])

    # ---- Automation tab ------------------------------------------------------
    recommendations_html = _render_recommendations(recommendations)
    timed_jobs = sorted(
        (item for item in schedule_timeline if not item.get("recurring")),
        key=lambda item: str(item.get("time", "")),
    )
    monitor_jobs = [item for item in schedule_timeline if item.get("recurring")]
    # The strip on the Now tab names the next timed job; recurring monitors fire too often to be useful there.
    next_timed_job = next((item for item in timed_jobs if item.get("state") in {"next", "upcoming"}), None)
    if next_timed_job is not None:
        next_job_when = str(next_timed_job.get("time", "--"))
        next_job_name = str(next_timed_job.get("name", ""))
    else:
        next_job_when, next_job_name = next_action_relative, next_action_title
    timed_rows_html = _render_timeline_rows(timed_jobs) or (
        '<tr><td colspan="3" class="muted">No timed jobs scheduled today.</td></tr>'
    )
    monitor_rows_html = _render_timeline_rows(monitor_jobs) or (
        '<tr><td colspan="3" class="muted">No background monitors scheduled today.</td></tr>'
    )
    action_rows = "\n".join(
        "<tr>"
        f'<td class="t">{esc(str(row.get("timestamp", "")).replace("T", " "))}</td>'
        f"<td><code>{esc(row.get('command', ''))}</code></td>"
        f"<td>{esc(row.get('action', ''))}</td>"
        f'<td class="r">{esc(row.get("soc", ""))}</td>'
        f'<td class="r">{esc(row.get("previous_mode", ""))}</td>'
        "</tr>"
        for row in last_actions
    ) or '<tr><td colspan="5" class="muted">No recent mode decisions recorded.</td></tr>'
    upcoming_override_rows_html = "\n".join(
        "<tr>"
        + f'<td class="t">{esc(d)}</td>'
        + "<td>{}</td>".format(esc(n) if n else '<span class="muted">—</span>')
        + f"<td>{esc(a)}</td>"
        + "</tr>"
        for d, n, a in (
            (row["date"], row["note"], row["action"]) for row in upcoming_overrides
        )
    )
    upcoming_overrides_html = (
        '<div class="table-wrap"><table><thead><tr><th>Date</th><th>Note</th><th>Actions</th></tr></thead>'
        f"<tbody>{upcoming_override_rows_html}</tbody></table></div>"
        if upcoming_overrides
        else '<p class="muted">No overrides are scheduled. An override for today also shows as a banner on the Now tab.</p>'
    )
    guard_rows_html = _kv_rows(
        [
            ("Preserve Threshold", threshold_display),
            ("SBU Return Guard", f"{sbu_guard['minimum_soc']:g}% {sbu_guard['state']}"),
            ("Configured charge rate", battery_charge_rate_display),
            ("Pause State", pause),
            ("Today Override", override_note),
            ("Skipped today", skipped or "none"),
        ]
    )

    # ---- Observed supply and hourly load (read-only views) ------------------
    supply = dashboard_data.get("supply") or {}
    supply_strip = _supply_strip_text(supply.get("current"))
    supply_rows_html = _render_supply_rows(supply.get("events") or []) or (
        '<tr><td colspan="5" class="muted">No grid-voltage readings yet.</td></tr>'
    )
    supply_since = str(supply.get("since") or "")
    supply_note = (
        f"From the grid voltage in each dashboard reading since {supply_since[:16].replace('T', ' ')}; "
        "each edge is the pair of readings either side of it."
        if supply_since
        else "Recorded from the grid voltage in each dashboard reading."
    )
    load_profile = planner.get("load_profile")
    load_profile_json = _json_for_script(load_profile.get("hours") if isinstance(load_profile, dict) else {})
    load_profile_night = _load_profile_night_text(load_profile if isinstance(load_profile, dict) else None)
    utility_units_html = _render_utility_units_panel(dashboard_data.get("utility_units"))

    # ---- System tab ----------------------------------------------------------
    pvoutput_badge, pvoutput_badge_class, pvoutput_detail = _pvoutput_status(
        dashboard_data["pvoutput"], now,
    )
    health_rows_html = _render_health_rows(
        [
            ("Inverter Mode", bat_status, mode, mode_badge_class),
            ("Grid Bypass", bypass_status_detail, bypass_badge_label, bypass_badge_class),
            ("Data Quality", quality_detail, quality_display, quality_badge_class),
            ("Emergency Alert", "Battery SOC emergency threshold.", alert, emergency_badge_class),
            ("Cloud Streak", "Consecutive failed Growatt cloud reads.", str(cloud_streak), cloud_badge_class),
            ("SBU Guard", str(sbu_guard["detail"]), str(sbu_guard["state"]), guard_badge_class),
            (
                "Top-up",
                " ".join(topup_status.get("warnings", [])) or "Completion monitoring healthy.",
                "Active" if topup_status.get("active") else "Clear",
                topup_badge_class,
            ),
            ("PVOutput", pvoutput_detail, pvoutput_badge, pvoutput_badge_class),
        ]
    )
    source_rows_html = "\n".join(
        "<tr>"
        f"<td>{esc(label)}</td>"
        f"<td><code>{esc(path or 'not reported')}</code></td>"
        "</tr>"
        for label, path in [
            ("SOC", live_metrics.get("soc_source", "")),
            ("Mode", live_metrics.get("mode_source", "")),
            ("PV power", metric_sources.get("pv_w", "")),
            ("PV today", metric_sources.get("pv_today_kwh", "")),
            ("Load today", metric_sources.get("load_today_kwh", "")),
            ("Grid today", metric_sources.get("grid_today_kwh", "")),
            ("Battery charge today", metric_sources.get("charge_today_kwh", "")),
        ]
    )
    insight_badge = _inline_badge(
        str(daily_insights.get("title", "Learning")),
        _status_badge_class(str(daily_insights.get("status", "unknown"))),
    )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#0f1318">
  <meta name="color-scheme" content="dark light">
  <meta name="application-name" content="Growatt Energy Dashboard">
  <meta name="apple-mobile-web-app-title" content="Growatt">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <meta http-equiv="refresh" content="300">
  <link rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials">
  <link rel="icon" href="/dashboard-icon.svg" type="image/svg+xml">
  <link rel="apple-touch-icon" href="/dashboard-icon-180.png" sizes="180x180">
  <title>Growatt Dashboard</title>
  <style>{DASHBOARD_CSS}</style>
</head>
<body data-generated-at="{esc(generated_at_iso)}">
  <div class="app">
  <header class="topbar">
    <div class="brand"><span class="brand-mark" aria-hidden="true"></span>Solar Inverter <span class="muted">· Growatt</span></div>
    <nav class="tabs" aria-label="Dashboard views">
      <a href="#now" data-tab="now">Now</a>
      <a href="#energy" data-tab="energy">Energy</a>
      <a href="#automation" data-tab="automation">Automation</a>
      <a href="#system" data-tab="system">System</a>
    </nav>
    <div class="top-actions">
      {attention_html}
      <span class="pill">Mode: {esc(mode)}</span>
      {f'<span class="pill" title="App SOC matches Growatt; {esc(soc_note)} differs">{esc(soc_note)}</span>' if soc_note else ""}
      <span class="muted small" data-refresh-age="short">Updated {esc(generated_at.strftime('%H:%M'))}</span>
      <button class="theme-toggle" id="refresh-now-btn" type="button" title="Refresh dashboard and PVOutput now">Refresh</button>
      <button class="theme-toggle" id="theme-toggle-btn" type="button" onclick="toggleDashTheme()">Light</button>
    </div>
  </header>
  <main>

    <section class="tab-panel" id="tab-now" data-tab-panel="now" aria-label="Now">
      <div class="lead">
        <h1>{esc(str(home_status.get("headline", "Home energy is stable")))}</h1>
        <p class="muted">{esc(generated_at.strftime('%a %d %b'))} · {esc(_weather_str)}</p>
      </div>
      <div class="alerts">
        <div class="alert alert-warn" data-stale-alert hidden>
          <span class="badge badge-warn">Data is stale</span>
          <span data-refresh-age>The dashboard has not refreshed recently.</span>
        </div>
        {alerts_html}
      </div>
      <div class="live-band" aria-label="Live power right now">
        {live_band_html}
      </div>
      <div class="tiles" aria-label="Key details at a glance">
        {solar_tile}
        {battery_tile}
        {topup_tile}
      </div>
      <div class="charts">
        <article class="panel">
          <div class="eyebrow">
            <h2>Power, Last 24 Hours</h2>
            <div class="legend">
              <span><i class="line seg-solar"></i>Solar</span>
              <span><i class="line seg-load"></i>Load</span>
              <span><i class="line seg-grid"></i>Grid</span>
            </div>
          </div>
          <div class="chart" id="power-trend-chart"></div>
        </article>
        <article class="panel">
          <div class="eyebrow"><h2>Battery SOC, Last 24 Hours</h2></div>
          <div class="chart" id="soc-trend-chart" data-reference="{esc(f'{reserve_target_value:g}' if reserve_target_value is not None else '')}"></div>
        </article>
        <article class="panel">
          <div class="eyebrow">
            <h2>7-Day Supply Mix</h2>
            <div class="legend">
              <span><i class="seg-solar"></i>Solar</span>
              <span><i class="seg-grid"></i>Grid</span>
              <span><i class="line seg-ink"></i>Load</span>
            </div>
          </div>
          <div class="chart" id="supply-energy-chart"></div>
        </article>
      </div>
      <div class="strip">
        <div title="{esc(next_action_detail)}"><span>Next Automation</span> <b>{esc(next_job_when)}</b> {esc(next_job_name)}</div>
        <div><span>Outages</span> <b>{esc(profile_outages)}</b></div>
        <div><span>Profile</span> <b>{esc(profile_label)}</b></div>
        <div><span>Estate Supply</span> <b>{esc(supply_strip)}</b></div>
      </div>
    </section>

    <section class="tab-panel" id="tab-energy" data-tab-panel="energy" aria-label="Energy">
      <div class="energy-subnav">
        <div class="segmented" role="group" aria-label="Energy views">
          <button type="button" data-energy-subview="overview" aria-pressed="true">Overview</button>
          <button type="button" data-energy-subview="history" aria-pressed="false">History</button>
          <button type="button" data-energy-subview="units" aria-pressed="false">Units</button>
        </div>
      </div>

      <div class="stack active" data-energy-panel="overview">
        <div class="two">
          <article class="panel">
            <div class="eyebrow"><h2>Today's Balance</h2>{_inline_badge('Data ' + quality_display, quality_badge_class)}</div>
            {balance_html}
          </article>
          <article class="panel">
            <div class="eyebrow"><h2>Energy Insights</h2>{insight_badge}</div>
            <div class="table-wrap"><table>
              <thead><tr><th>Measure</th><th class="r">Today</th><th class="r">Usual</th><th class="r">Status</th></tr></thead>
              <tbody>{insight_rows_html}</tbody>
            </table></div>
            <p class="muted small">Same-time comparison against recent local history, without extra Growatt calls.</p>
          </article>
        </div>
        <article class="panel">
          <div class="eyebrow">
            <h2>Load by Hour, kW</h2>
            <div class="legend">
              <span><i class="seg-load"></i>Typical (median)</span>
              <span><i class="line seg-ink"></i>High (80th percentile)</span>
            </div>
          </div>
          <div class="chart" id="load-profile-chart"></div>
          <p class="muted small">{esc(load_profile_night)} Used by the night planner with the clamped recency blend.</p>
        </article>
        <details class="panel source-drawer" id="energy-diagnostics">
          <summary>Battery, forecast &amp; outlook diagnostics</summary>
          <div class="stack">
            <div class="two">
              <article class="panel">
                <div class="eyebrow">
                  <h2>7-Day Battery Energy</h2>
                  <div class="legend"><span><i class="seg-battery"></i>Charge</span><span><i class="seg-neutral"></i>Discharge</span></div>
                </div>
                <div class="chart" id="battery-energy-chart"></div>
              </article>
              <article class="panel">
                <div class="eyebrow">
                  <h2>Solar Forecast Against Actual</h2>
                  <div class="legend"><span><i class="seg-neutral"></i>Forecast</span><span><i class="seg-solar"></i>Actual</span></div>
                </div>
                <div class="chart" id="forecast-accuracy-chart"></div>
              </article>
            </div>
            <article class="panel">
              <div class="eyebrow"><h2>Energy Outlook</h2>{_inline_badge('Confidence: ' + str(energy_outlook_view['confidence']), 'badge-neutral')}</div>
              <div class="table-wrap"><table><tbody>{outlook_rows_html}</tbody></table></div>
            </article>
          </div>
        </details>
      </div>

      <div class="stack" data-energy-panel="history">
        <article class="panel" id="energy-trend">
          <div class="eyebrow">
            <h2>Energy Trend</h2>
            <div class="trend-controls">
              <div class="stepper">
                <button type="button" data-trend-step="-1" aria-label="Previous period">&#8249;</button>
                <span data-trend-period aria-live="polite">--</span>
                <button type="button" data-trend-step="1" aria-label="Next period">&#8250;</button>
              </div>
              <div class="segmented" role="group" aria-label="Group energy by">
                <button type="button" data-trend-view="day" aria-pressed="true">Day</button>
                <button type="button" data-trend-view="month" aria-pressed="false">Month</button>
                <button type="button" data-trend-view="year" aria-pressed="false">Year</button>
              </div>
            </div>
          </div>
          <div class="legend">
            <span><i class="seg-solar"></i>Solar <b data-trend-total="solar">--</b></span>
            <span><i class="seg-grid"></i>Utility <b data-trend-total="utility">--</b></span>
            <span><i class="seg-load"></i>Load <b data-trend-total="load">--</b></span>
          </div>
          <div class="chart" id="energy-trend-chart"></div>
          <div class="trend-summary" data-trend-summary hidden>
            <div class="trend-summary-grid">
              <div class="trend-stat">
                <span class="trend-stat-label" data-trend-stat-label="grid-share">Grid Share</span>
                <b class="trend-stat-value" data-trend-stat="grid-share">--</b>
                <span class="trend-stat-sub" data-trend-stat-sub="grid-share"></span>
              </div>
              <div class="trend-stat">
                <span class="trend-stat-label" data-trend-stat-label="vs-prev">vs Previous Month</span>
                <b class="trend-stat-value" data-trend-stat="vs-prev">--</b>
                <span class="trend-stat-sub" data-trend-stat-sub="vs-prev"></span>
              </div>
              <div class="trend-stat">
                <span class="trend-stat-label" data-trend-stat-label="overhead">System Overhead</span>
                <b class="trend-stat-value" data-trend-stat="overhead">--</b>
                <span class="trend-stat-sub" data-trend-stat-sub="overhead"></span>
              </div>
            </div>
            <p class="trend-verdict" data-trend-verdict></p>
          </div>
          <p class="muted small" data-trend-note>Past days come from the finalized daily ledger; today is live so far.</p>
        </article>
        {energy_rankings_html}
      </div>

      <div class="stack" data-energy-panel="units">
        {utility_units_html}
      </div>
    </section>

    <section class="tab-panel" id="tab-automation" data-tab-panel="automation" aria-label="Automation">
      <article class="panel" id="dashboard-controls" aria-label="Dashboard controls">
        <div class="eyebrow">
          <h2>Controls</h2>
          <span class="muted small" id="controls-status" aria-live="polite">Same actions as Discord · guarded by command locks</span>
        </div>
        <div class="controls-grid">
          <div class="control-group">
            <div class="control-head">
              <h3>Automation</h3>
              <span class="pill" id="ctrl-pause-state">Active</span>
            </div>
            <div class="control-row">
              <button type="button" class="pill profile-button" data-ctrl-action="pause" data-ctrl-hours="4">Pause 4h</button>
              <button type="button" class="pill profile-button" data-ctrl-action="pause" data-ctrl-hours="24">Pause 24h</button>
              <button type="button" class="pill profile-button" data-ctrl-action="pause" data-ctrl-hours="72">Pause 72h</button>
              <button type="button" class="pill profile-button" data-ctrl-action="resume" id="ctrl-resume-btn">Resume</button>
            </div>
            <form class="control-form" id="ctrl-pause-form">
              <label>Hours<input type="number" name="hours" min="0.5" max="168" step="0.5" placeholder="12"></label>
              <label class="grow">Reason<input type="text" name="reason" placeholder="Away Thu-Sun"></label>
              <button type="submit" class="pill profile-button">Pause</button>
            </form>
            <div class="control-sub">
              <span class="muted small">Outage days</span>
              <div class="segmented" role="group" aria-label="Outage days mode" id="ctrl-outage-group">
                <button type="button" data-ctrl-outage="auto" aria-pressed="true">Auto</button>
                <button type="button" data-ctrl-outage="all" aria-pressed="false">All days</button>
                <button type="button" data-ctrl-outage="weekdays" aria-pressed="false">Weekdays</button>
              </div>
            </div>
          </div>

          <div class="control-group">
            <div class="control-head">
              <h3>Inverter &amp; Top-up</h3>
              <span class="pill" id="ctrl-topup-state">Idle</span>
            </div>
            <div class="control-row">
              <button type="button" class="pill profile-button" data-ctrl-action="sbu" data-ctrl-confirm="Switch inverter back to SBU priority?">Switch to SBU</button>
              <button type="button" class="pill profile-button control-warn" data-ctrl-action="utility" data-ctrl-confirm="Switch inverter to Utility first?">Switch to Utility</button>
              <button type="button" class="pill profile-button" data-ctrl-action="preserve" data-ctrl-confirm="Run preserve-battery threshold check now?">Run Preserve</button>
              <button type="button" class="pill profile-button control-warn" data-ctrl-action="topup_cancel" data-ctrl-confirm="Cancel active top-up and return to SBU?" id="ctrl-topup-cancel-btn" disabled>Cancel Top-up</button>
            </div>
            <form class="control-form" id="ctrl-topup-form">
              <label>Minutes<input type="number" name="minutes" min="1" max="180" step="1" placeholder="60"></label>
              <label>or Target %<input type="number" name="target_soc" min="1" max="100" step="1" placeholder="80"></label>
              <button type="submit" class="pill profile-button control-warn">Start Top-up</button>
            </form>
            <form class="control-form" id="ctrl-adopt-form">
              <label>Adopt target %<input type="number" name="target_soc" min="1" max="100" step="1" placeholder="80"></label>
              <button type="submit" class="pill profile-button">Adopt Utility</button>
            </form>
          </div>

          <div class="control-group">
            <div class="control-head">
              <h3>Alerts</h3>
              <span class="pill" id="ctrl-alerts-state">All enabled</span>
            </div>
            <div class="control-sub">
              <span class="muted small">Snooze waste alert</span>
              <div class="control-row">
                <button type="button" class="pill profile-button" data-ctrl-action="snooze_waste" data-ctrl-duration="30m">30m</button>
                <button type="button" class="pill profile-button" data-ctrl-action="snooze_waste" data-ctrl-duration="2h">2h</button>
                <button type="button" class="pill profile-button" data-ctrl-action="snooze_waste" data-ctrl-duration="today">Today</button>
              </div>
            </div>
            <div class="control-sub">
              <span class="muted small">Mute / Unmute</span>
              <div class="control-row">
                <button type="button" class="pill profile-button" id="ctrl-toggle-battery-mute" data-ctrl-mute-target="battery">Mute Battery</button>
                <button type="button" class="pill profile-button" id="ctrl-toggle-waste-mute" data-ctrl-mute-target="waste">Mute Waste</button>
                <button type="button" class="pill profile-button" data-ctrl-action="unmute_alert" data-ctrl-target="both">Unmute All</button>
              </div>
            </div>
          </div>
        </div>
      </article>
      <dialog id="control-confirm" class="profile-dialog" aria-labelledby="control-confirm-title">
        <div class="label" id="control-confirm-title">Confirm inverter action</div>
        <p class="muted small" id="control-confirm-desc" style="margin-top:8px;"></p>
        <div class="profile-actions">
          <button type="button" class="pill profile-button" id="control-confirm-cancel">Cancel</button>
          <button type="button" class="pill profile-button profile-confirm" id="control-confirm-ok">Confirm</button>
        </div>
      </dialog>
      <div class="two">
        <article class="panel profile-card" id="estate-profile" aria-label="Estate schedule profile">
          <div class="eyebrow"><h2>Estate Profile</h2><span class="pill" id="profile-label">{esc(profile_label)}</span></div>
          <p id="profile-description">{esc(profile_description)}</p>
          <p class="muted small" id="profile-outages">Outages: {esc(profile_outages)}</p>
          <p class="muted small">{esc(profile_line)}</p>
          <div id="profile-buttons" class="profile-actions">{profile_buttons_html}</div>
        </article>
        <article class="panel">
          <div class="eyebrow"><h2>Recommendations</h2></div>
          <div class="recs">{recommendations_html}</div>
        </article>
      </div>
      <dialog id="profile-confirm" class="profile-dialog" aria-labelledby="profile-confirm-title">
        <form method="post" action="/profile" id="profile-confirm-form">
          <input type="hidden" name="name" id="profile-confirm-name">
          <div class="label" id="profile-confirm-title">Switch estate profile</div>
          <div class="muted small" id="profile-confirm-desc"></div>
          <div class="profile-detail">
            <strong>Outages</strong>
            <div class="muted small" id="profile-confirm-outages"></div>
          </div>
          <div class="profile-detail">
            <strong>Preserve / mode jobs</strong>
            <ul class="profile-job-list" id="profile-confirm-jobs"></ul>
          </div>
          <div class="profile-actions">
            <button type="button" class="pill profile-button" id="profile-confirm-cancel">Cancel</button>
            <button type="submit" class="pill profile-button profile-confirm">Confirm switch</button>
          </div>
        </form>
      </dialog>
      <article class="panel" id="observed-supply">
        <div class="eyebrow"><h2>Observed Supply</h2>{_inline_badge(supply_strip, "badge-ok" if supply_strip == "On" else "badge-neutral")}</div>
        <div class="table-wrap"><table>
          <thead><tr><th>Date</th><th>Scheduled</th><th>Went off</th><th>Came back</th><th class="r">SOC at cut</th></tr></thead>
          <tbody>{supply_rows_html}</tbody>
        </table></div>
        <p class="muted small">{esc(supply_note)}</p>
      </article>
      <div class="two">
        <article class="panel">
          <div class="eyebrow">
            <h2>Automation History</h2>
            <div class="legend">
              <span><i class="seg-battery"></i>Preserve</span>
              <span><i class="seg-grid"></i>Utility</span>
              <span><i class="seg-solar"></i>Watchdog</span>
            </div>
          </div>
          <div class="chart" id="history-chart"></div>
        </article>
        <article class="panel">
          <div class="eyebrow"><h2>Upcoming Overrides</h2><span class="muted small">{len(upcoming_overrides)} active</span></div>
          {upcoming_overrides_html}
        </article>
      </div>
      <article class="panel">
        <div class="eyebrow"><h2>Recent Mode Decisions</h2><span class="muted small">Latest mode decisions from the local audit trail.</span></div>
        <div class="table-wrap"><table>
          <thead><tr><th>Time</th><th>Command</th><th>Action</th><th class="r">SOC</th><th class="r">Previous Mode</th></tr></thead>
          <tbody>{action_rows}</tbody>
        </table></div>
      </article>
      <div class="two">
        <article class="panel">
          <div class="eyebrow"><h2>Today&#8217;s Schedule</h2><span class="muted small">{len(timed_jobs)} jobs · {esc(now.strftime('%A, %Y-%m-%d'))}</span></div>
          <div class="table-wrap"><table>
            <thead><tr><th>Time</th><th>Job</th><th class="r">Status</th></tr></thead>
            <tbody>{timed_rows_html}</tbody>
          </table></div>
        </article>
        <div class="stack">
          <article class="panel">
            <div class="eyebrow"><h2>Background Monitors</h2><span class="muted small">{len(monitor_jobs)} recurring</span></div>
            <div class="table-wrap"><table><tbody>{monitor_rows_html}</tbody></table></div>
          </article>
          <article class="panel">
            <div class="eyebrow"><h2>Thresholds and Guards</h2></div>
            <dl class="kv">{guard_rows_html}</dl>
            <p class="muted small">{esc(threshold_reason)}</p>
          </article>
        </div>
      </div>
    </section>

    <section class="tab-panel" id="tab-system" data-tab-panel="system" aria-label="System">
      <article class="panel">
        <div class="eyebrow">
          <h2>System Status</h2>
          {_inline_badge("All systems OK" if dashboard_health_ok else "Needs attention", "badge-ok" if dashboard_health_ok else "badge-warn")}
        </div>
        <div class="table-wrap"><table><tbody>
          <tr>
            <td class="health-label">Dashboard Health</td>
            <td data-refresh-age>Generated just now; stale after {esc(stale_minutes_text)} minutes.</td>
            <td class="r"><span class="badge badge-ok" data-refresh-badge data-generated-at="{esc(generated_at_iso)}" data-stale-minutes="{esc(stale_minutes_text)}">OK</span></td>
          </tr>
          {health_rows_html}
        </tbody></table></div>
        <p class="muted small">Generated {esc(generated_at.strftime('%Y-%m-%d %H:%M:%S %Z'))} · page refreshes every 5 minutes.</p>
      </article>
      <details class="panel source-drawer">
        <summary>Metric source paths</summary>
        <div class="table-wrap"><table><thead><tr><th>Metric</th><th>Source</th></tr></thead><tbody>{source_rows_html}</tbody></table></div>
      </details>
    </section>

    <script id="chart-data" type="application/json">{chart_data_json}</script>
    <script id="energy-history-data" type="application/json">{energy_history_json}</script>
    <script id="metric-history-data" type="application/json">{metric_history_json}</script>
    <script id="forecast-history-data" type="application/json">{forecast_history_json}</script>
    <script id="load-profile-data" type="application/json">{load_profile_json}</script>
  </main>
  </div>
  <script>{DASHBOARD_JS}</script>
</body>
</html>
"""
