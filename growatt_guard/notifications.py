from __future__ import annotations

import logging
from typing import Any

import requests

from growatt_guard.state import (
    clear_device_lost_state,
    clear_growatt_cloud_failure_state,
    clear_pvoutput_failure_state,
    parse_utc_datetime,
    read_device_lost_state,
    read_growatt_cloud_failure_state,
    read_pvoutput_failure_state,
    utc_now,
    write_device_lost_state,
    write_growatt_cloud_failure_state,
    write_pvoutput_failure_state,
)

_COLOR_OK = 0x57F287
_COLOR_WARN = 0xFEE75C
_COLOR_FAIL = 0xED4245

# Re-notify this often while the inverter stays silent, so a dongle that stays
# down for hours cannot look like a single alert that was already handled.
DEVICE_LOST_REALERT_MINUTES = 60


def _f(name: str, value: str, inline: bool = True) -> dict:
    return {"name": name, "value": str(value) or "—", "inline": inline}


def _embed(title: str, color: int, fields: list[dict], description: str = "") -> dict:
    result: dict[str, Any] = {
        "title": title,
        "color": color,
        "fields": fields,
        "timestamp": utc_now().isoformat(),
    }
    if description:
        result["description"] = description
    return result


def truncate_discord_message(message: str) -> str:
    if len(message) <= 1900:
        return message
    return message[:1890] + "...[truncated]"


def _post_webhook(config: Any, payload: dict) -> bool:
    headers = {"User-Agent": "growatt-spf-battery-guard/1.0"}
    try:
        response = requests.post(config.discord_webhook_url, json=payload, headers=headers, timeout=10)
    except requests.RequestException as exc:
        body = ""
        resp = getattr(exc, "response", None)
        if resp is not None and resp.text:
            body = f": {resp.text[:500]}"
        logging.warning("Discord notification failed: %s%s", exc, body)
        return False
    if response.status_code >= 300:
        logging.warning("Discord webhook returned HTTP %s: %s", response.status_code, response.text[:500])
        return False
    return True


def send_discord_message(config: Any, message: str) -> bool:
    if not config.discord_webhook_url:
        return False
    return _post_webhook(config, {"username": "Growatt Guard", "content": truncate_discord_message(message)})


def send_discord_embed(config: Any, embed: dict) -> bool:
    if not config.discord_webhook_url:
        return False
    return _post_webhook(config, {"username": "Growatt Guard", "embeds": [embed]})


# --- Pre-built embed builders ---

def embed_morning_watch(result: dict[str, Any]) -> dict:
    """One embed listing every watch condition that fired over a night and its morning."""
    facts = result.get("facts") or {}
    triggers = result.get("triggers") or []
    fields = [
        _f(f"[{t['watch']}] {t['title']}"[:256], str(t["detail"])[:1024], inline=False)
        for t in triggers[:20]
    ]
    return _embed(
        f"Morning watch fired for {facts.get('date', '?')}",
        _COLOR_WARN,
        fields,
        description="Run the manual morning read and record it in ROADMAP Standing Watches.",
    )


def embed_mode_switch_utility(
    soc: float | None,
    previous_mode: str,
    threshold: float | None = None,
    weather_category: str = "",
    reason: str = "",
) -> dict:
    fields = []
    if soc is not None:
        fields.append(_f("Battery SOC", f"{soc:g}%"))
    if threshold is not None:
        thr = f"{threshold:g}%" + (f" ({weather_category})" if weather_category else "")
        fields.append(_f("Threshold", thr))
    fields.append(_f("Mode", f"{previous_mode} → Utility first" if previous_mode else "→ Utility first"))
    if reason:
        fields.append(_f("Reason", reason, inline=False))
    return _embed("Switched to Utility first", _COLOR_WARN, fields)


def embed_mode_switch_sbu(soc: float | None, previous_mode: str) -> dict:
    fields = []
    if soc is not None:
        fields.append(_f("Battery SOC", f"{soc:g}%"))
    fields.append(_f("Mode", f"{previous_mode} → SBU priority" if previous_mode else "→ SBU priority"))
    return _embed("Returned to SBU priority", _COLOR_OK, fields)


def embed_sbu_return_blocked(
    command: str,
    soc: float | None,
    threshold: float,
    previous_mode: str,
) -> dict:
    fields = [
        _f("Command", command),
        _f("Battery SOC", f"{soc:g}%" if soc is not None else "unavailable"),
        _f("Minimum return SOC", f"{threshold:g}%"),
        _f("Current mode", previous_mode or "unknown"),
        _f(
            "Action",
            "Stayed on Utility. Use an explicit low-SOC override with a reason only when outage conditions require it.",
            inline=False,
        ),
    ]
    return _embed("SBU return blocked by low-SOC guard", _COLOR_FAIL, fields)


def embed_mode_not_confirmed(command: str, expected_mode: str) -> dict:
    fields = [
        _f("Command", command),
        _f("Expected", expected_mode),
        _f("Detail", "Switch command accepted but outputConfig did not update on re-read — check the inverter.", inline=False),
    ]
    return _embed("⚠️ Switch not confirmed", _COLOR_FAIL, fields)


def embed_preserve_skipped(soc: float, threshold: float, weather_category: str, reason: str) -> dict:
    thr = f"{threshold:g}%" + (f" ({weather_category})" if weather_category else "")
    fields = [
        _f("Battery SOC", f"{soc:g}%"),
        _f("Threshold", thr),
        _f("Reason", reason, inline=False),
    ]
    return _embed("SOC above threshold — no switch", _COLOR_OK, fields)


def embed_watchdog_repaired(soc: float | None, previous_mode: str) -> dict:
    fields = []
    if soc is not None:
        fields.append(_f("Battery SOC", f"{soc:g}%"))
    fields.append(_f("Was", previous_mode or "unknown"))
    fields.append(_f("Repaired to", "SBU priority"))
    return _embed("⚠️ SBU watchdog repaired", _COLOR_WARN, fields)


def embed_watchdog_failed(detail: str) -> dict:
    return _embed("❌ SBU watchdog failed", _COLOR_FAIL, [_f("Detail", detail, inline=False)])


def embed_battery_alert(soc: float, threshold: float, output_mode: str) -> dict:
    fields = [
        _f("Battery SOC", f"{soc:g}%"),
        _f("Threshold", f"{threshold:g}%"),
        _f("Output mode", output_mode),
    ]
    return _embed("🔋 Emergency: low battery", _COLOR_FAIL, fields)


def embed_utility_unavailable_alert(soc: float, threshold: float, output_mode: str, evidence: str) -> dict:
    fields = [
        _f("Battery SOC", f"{soc:g}%"),
        _f("Threshold", f"{threshold:g}%"),
        _f("Output mode", output_mode),
        _f("Utility/charging", "not detected", inline=True),
        _f("Evidence", evidence or "no grid bypass or AC charge detected", inline=False),
        _f("Action", "Check utility input/breaker/charger now; keep charging until SOC recovers.", inline=False),
    ]
    return _embed("❌ Low battery and utility not detected", _COLOR_FAIL, fields)


def embed_battery_cleared(soc: float, recovery_soc: float, output_mode: str) -> dict:
    fields = [
        _f("Battery SOC", f"{soc:g}%"),
        _f("Recovery threshold", f"{recovery_soc:g}%"),
        _f("Output mode", output_mode),
    ]
    return _embed("✅ Battery alert cleared", _COLOR_OK, fields)


def embed_bypass_alert(soc: float, threshold: float, output_mode: str, reason: str) -> dict:
    fields = [
        _f("Battery SOC", f"{soc:g}%"),
        _f("Alert threshold", f"> {threshold:g}%"),
        _f("Output mode", output_mode),
        _f("Evidence", reason or "bypass detected", inline=False),
    ]
    return _embed("⚠️ Grid bypass detected", _COLOR_WARN, fields)


def embed_bypass_cleared(soc: float, threshold: float, output_mode: str) -> dict:
    fields = [
        _f("Battery SOC", f"{soc:g}%"),
        _f("Alert threshold", f"> {threshold:g}%"),
        _f("Output mode", output_mode),
    ]
    return _embed("✅ Grid bypass cleared", _COLOR_OK, fields)


def embed_cloud_failure(command: str, count: int, threshold: int, message: str) -> dict:
    fields = [
        _f("Command", command),
        _f("Failures", f"{count}/{threshold}"),
        _f("Latest error", message[:500], inline=False),
    ]
    return _embed("⚠️ Growatt cloud failures", _COLOR_FAIL, fields)


def embed_device_lost(
    command: str,
    last_seen: str | None,
    *,
    soc: float | None = None,
    re_notify: bool = False,
) -> dict:
    fields = [
        _f("Blocked command", command),
        _f("Last seen", last_seen or "unknown"),
    ]
    if soc is not None:
        # Frozen with the rest of the snapshot, so label it as last-known rather
        # than presenting a stale SOC as a live reading.
        fields.append(_f("Last known SOC", f"{soc:g}% (stale)"))
    fields.append(
        _f(
            "Effect",
            "Growatt is still serving the last snapshot, so SOC and mode readings are "
            "frozen. Mode changes are blocked until the inverter reports again.",
            inline=False,
        )
    )
    title = (
        "\u26a0\ufe0f Inverter still not reporting"
        if re_notify
        else "\u26a0\ufe0f Inverter not reporting"
    )
    return _embed(title, _COLOR_FAIL, fields)


def embed_device_reporting(last_seen: str | None) -> dict:
    return _embed(
        "\u2705 Inverter reporting again",
        _COLOR_OK,
        [_f("Last seen while lost", last_seen or "unknown")],
    )


def embed_cloud_recovered(count: int) -> dict:
    return _embed("✅ Growatt cloud recovered", _COLOR_OK, [_f("Consecutive failures", str(count))])


def embed_pvoutput_failure(count: int, message: str) -> dict:
    fields = [
        _f("Failures", str(count)),
        _f("Latest error", message[:500], inline=False),
        _f("Dashboard", "Still refreshing; only the PVOutput upload is affected.", inline=False),
    ]
    return _embed("⚠️ PVOutput upload delayed", _COLOR_WARN, fields)


def embed_pvoutput_recovered(count: int) -> dict:
    return _embed("✅ PVOutput uploads recovered", _COLOR_OK, [_f("Failed refreshes", str(count))])


def embed_automation_failure(command: str, message: str) -> dict:
    fields = [
        _f("Command", command),
        _f("Error", message[:1024], inline=False),
    ]
    return _embed(f"❌ Automation error: {command}", _COLOR_FAIL, fields)


def embed_app_health_failed(
    app_name: str,
    failures: int,
    threshold: int,
    detail: str,
    recovery: str,
) -> dict:
    fields = [
        _f("Application", app_name),
        _f("Failures", f"{failures}/{threshold}"),
        _f("Health check", detail[:500], inline=False),
        _f("Recovery", recovery[:500], inline=False),
    ]
    return _embed(f"❌ {app_name} health check failed", _COLOR_FAIL, fields)


def embed_app_health_auto_recovered(app_name: str, failures: int, detail: str) -> dict:
    fields = [
        _f("Application", app_name),
        _f("Consecutive failures", str(failures)),
        _f("Recovery", detail[:500], inline=False),
    ]
    return _embed(f"⚠️ {app_name} recovered automatically", _COLOR_WARN, fields)


def embed_app_health_recovered(app_name: str, failures: int) -> dict:
    fields = [
        _f("Application", app_name),
        _f("Previous failures", str(failures)),
    ]
    return _embed(f"✅ {app_name} health recovered", _COLOR_OK, fields)


def embed_summary(title: str, text: str) -> dict:
    return _embed(title, _COLOR_OK, [], description=text[:4096])


def embed_soc_divergence(
    *,
    display_soc: float,
    display_path: str,
    bms_soc: float | None,
    bms_path: str,
    delta: float,
) -> dict:
    bms_text = "unavailable" if bms_soc is None else f"{bms_soc:g}% ({bms_path})"
    return _embed(
        "Battery SOC sources disagree",
        _COLOR_WARN,
        [
            {"name": "Growatt app / device SOC", "value": f"{display_soc:g}% ({display_path})", "inline": False},
            {"name": "BMS SOC", "value": bms_text, "inline": False},
            {"name": "Delta", "value": f"{delta:g}%", "inline": True},
        ],
        description=(
            "Growatt published two SOC values that differ by more than "
            f"{delta:g}%. The dashboard follows Growatt app/device SOC; "
            "preserve-battery and emergency alerts use the lower reading."
        ),
    )


GROWATT_CLOUD_FAILURE_PATTERNS = (
    "growatt login failed",
    "growatt login skipped",
    "login succeeded but no user id",
    "no growatt plants found",
    "no devices found",
    "was not found in plant",
    "could not determine plant id",
    "could not determine device serial",
    "could not find battery soc",
    "soc was not found",
    "spF output source was not found".lower(),
    "could not read current spf output source",
    "connectionerror",
    "connecttimeout",
    "readtimeout",
    "read timed out",
    "max retries exceeded",
    "name or service not known",
    "temporary failure in name resolution",
    "failed to establish a new connection",
)


def is_growatt_cloud_failure(message: str) -> bool:
    lower = message.lower()
    return any(pattern in lower for pattern in GROWATT_CLOUD_FAILURE_PATTERNS)


def record_growatt_cloud_failure(config: Any, command: str, message: str) -> None:
    state = read_growatt_cloud_failure_state() or {}
    count = int(state.get("count", 0)) + 1
    threshold = max(1, config.cloud_failure_alert_threshold)
    alerted = bool(state.get("alerted"))
    state.update(
        {
            "count": count,
            "alerted": alerted,
            "first_failure_at": state.get("first_failure_at") or utc_now().isoformat(),
            "last_failure_at": utc_now().isoformat(),
            "last_command": command,
            "last_message": message,
            "threshold": threshold,
        }
    )

    if count >= threshold and not alerted:
        if send_discord_embed(config, embed_cloud_failure(command, count, threshold, message)):
            state["alerted"] = True

    write_growatt_cloud_failure_state(state)


def record_device_lost(
    config: Any,
    command: str,
    last_seen: str | None,
    *,
    soc: float | None = None,
) -> None:
    # Kept separate from the cloud-failure streak: the cloud is answering fine, it is
    # the inverter that stopped reporting, and the two need different fixes.
    state = read_device_lost_state() or {}
    now = utc_now()
    alerted = bool(state.get("alerted"))
    last_alert_at = state.get("last_alert_at")

    # Alert on the first detection, then again every DEVICE_LOST_REALERT_MINUTES
    # while the outage persists. A state written before re-alert tracking existed
    # has no timestamp, so treat it as due rather than staying silent.
    due = not alerted
    if alerted:
        if last_alert_at:
            try:
                elapsed = (now - parse_utc_datetime(str(last_alert_at))).total_seconds()
                due = elapsed >= DEVICE_LOST_REALERT_MINUTES * 60
            except ValueError:
                due = True
        else:
            due = True

    state.update(
        {
            "alerted": alerted,
            "first_seen_lost_at": state.get("first_seen_lost_at") or now.isoformat(),
            "last_checked_at": now.isoformat(),
            "last_command": command,
            "last_seen": last_seen,
        }
    )
    if soc is not None:
        state["last_soc"] = soc

    if due and config.discord_notify_failure:
        if send_discord_embed(config, embed_device_lost(command, last_seen, soc=soc, re_notify=alerted)):
            state["alerted"] = True
            state["last_alert_at"] = now.isoformat()
            state["alert_count"] = int(state.get("alert_count", 0)) + 1

    write_device_lost_state(state)


def record_device_reporting(config: Any) -> None:
    state = read_device_lost_state()
    if not state:
        return
    was_alerted = bool(state.get("alerted"))
    last_seen = state.get("last_seen")
    clear_device_lost_state()
    if was_alerted and config.discord_notify_failure:
        send_discord_embed(config, embed_device_reporting(last_seen))


def record_growatt_cloud_success(config: Any) -> None:
    state = read_growatt_cloud_failure_state()
    if not state:
        return
    count = int(state.get("count", 0))
    was_alerted = bool(state.get("alerted"))
    clear_growatt_cloud_failure_state()
    if was_alerted and config.discord_notify_failure:
        send_discord_embed(config, embed_cloud_recovered(count))


def record_pvoutput_failure(config: Any, message: str) -> None:
    state = read_pvoutput_failure_state() or {}
    count = int(state.get("count", 0)) + 1
    alerted = bool(state.get("alerted"))
    state.update(
        {
            "count": count,
            "alerted": alerted,
            "first_failure_at": state.get("first_failure_at") or utc_now().isoformat(),
            "last_failure_at": utc_now().isoformat(),
            "last_message": message,
        }
    )
    if not alerted and config.discord_notify_failure:
        if send_discord_embed(config, embed_pvoutput_failure(count, message)):
            state["alerted"] = True
    write_pvoutput_failure_state(state)


def record_pvoutput_success(config: Any) -> None:
    state = read_pvoutput_failure_state()
    if not state:
        return
    count = int(state.get("count", 0))
    was_alerted = bool(state.get("alerted"))
    clear_pvoutput_failure_state()
    if was_alerted and config.discord_notify_failure:
        send_discord_embed(config, embed_pvoutput_recovered(count))


def notify_failure(config: Any | None, command: str, message: str) -> None:
    if config is None or not config.discord_notify_failure or command == "test-discord":
        return
    if is_growatt_cloud_failure(message):
        record_growatt_cloud_failure(config, command, message)
        return
    send_discord_embed(config, embed_automation_failure(command, message))


def embed_runtime_alert(runtime_min: float, load_w: float, soc: float) -> dict:
    from growatt_guard.growatt_api import format_duration_minutes
    fields = [
        _f("Battery SOC", f"{soc:g}%"),
        _f("Est. Runtime", format_duration_minutes(runtime_min)),
        _f("Load", f"{load_w:g} W"),
    ]
    return _embed("⚠️ Low battery runtime", _COLOR_WARN, fields)


def embed_runtime_alert_cleared(runtime_min: float | None, soc: float) -> dict:
    from growatt_guard.growatt_api import format_duration_minutes
    rt_str = format_duration_minutes(runtime_min) if runtime_min is not None else "unknown"
    fields = [
        _f("Battery SOC", f"{soc:g}%"),
        _f("Est. Runtime", rt_str),
    ]
    return _embed("✅ Runtime alert cleared", _COLOR_OK, fields)


def embed_topup_skipped_sunny(
    soc: float, skipped_min: int, forecast_kwh_m2: float, threshold_kwh_m2: float
) -> dict:
    from growatt_guard.growatt_api import format_duration_minutes
    fields = [
        _f("Battery SOC", f"{soc:g}%"),
        _f("Skipped topup", format_duration_minutes(skipped_min)),
        _f("Solar forecast", f"{forecast_kwh_m2:.1f} kWh/m²"),
        _f("Threshold", f"{threshold_kwh_m2:g} kWh/m²"),
    ]
    return _embed("☀️ Topup skipped — sunny forecast", _COLOR_OK, fields)


def embed_auto_topup_started(
    soc: float,
    topup_min: int,
    hours_to_sunrise: float,
    load_w: float,
    target_soc: float | None = None,
    completion_target_soc: float | None = None,
) -> dict:
    from growatt_guard.growatt_api import format_duration_minutes
    fields = [
        _f("Battery SOC", f"{soc:g}%"),
        _f("Topup duration", format_duration_minutes(topup_min)),
        _f("Sunrise in", format_duration_minutes(hours_to_sunrise * 60)),
        _f("Load", f"{load_w:g} W"),
    ]
    if completion_target_soc is not None:
        fields.append(_f("Topup target", f"{completion_target_soc:.0f}%"))
    if target_soc is not None:
        fields.append(_f("Target SOC at sunrise", f"{target_soc:g}%"))
    return _embed("⚡ Auto-topup started", _COLOR_WARN, fields)


def embed_topup_soc_started(
    current_soc: float,
    target_soc: float,
    eta_min: float,
    max_min: float,
    ownership: str = "owned",
) -> dict:
    from growatt_guard.growatt_api import format_duration_minutes
    action = "Adopted Utility" if ownership == "adopted" else "Topup started"
    fields = [
        _f("SOC", f"{current_soc:.0f}% → {target_soc:.0f}%"),
        _f("ETA", format_duration_minutes(eta_min)),
        _f("Max", format_duration_minutes(max_min)),
        _f("Return", "SBU when done", inline=False),
    ]
    return _embed(f"⚡ {action}", _COLOR_WARN, fields)


def embed_topup_soc_complete(
    start_soc: float,
    end_soc: float,
    target_soc: float,
    duration_min: float,
    ownership: str = "owned",
) -> dict:
    from growatt_guard.growatt_api import format_duration_minutes
    label = "Adopted Utility complete" if ownership == "adopted" else "Topup complete"
    fields = [
        _f("SOC", f"{start_soc:.0f}% → {end_soc:.0f}% (target {target_soc:.0f}%)"),
        _f("Duration", format_duration_minutes(duration_min)),
        _f("Returned to", "SBU"),
    ]
    return _embed(f"✅ {label}", _COLOR_OK, fields)


def embed_topup_below_target(
    start_soc: float,
    end_soc: float,
    target_soc: float,
    ownership: str = "owned",
) -> dict:
    label = "Adopted Utility below target" if ownership == "adopted" else "Topup below target"
    fields = [
        _f("SOC", f"{start_soc:.0f}% → {end_soc:.0f}%"),
        _f("Target", f"{target_soc:.0f}%"),
        _f("Note", "Max expiry reached before target; returned to SBU.", inline=False),
    ]
    return _embed(f"⚠️ {label}", _COLOR_WARN, fields)


def embed_topup_failed_low(
    end_soc: float,
    target_soc: float,
    ownership: str = "owned",
) -> dict:
    label = "Adopted Utility expired low" if ownership == "adopted" else "Topup expired low"
    fields = [
        _f("SOC at expiry", f"{end_soc:.0f}%"),
        _f("Target", f"{target_soc:.0f}%"),
        _f("Action", "Returned to SBU. Investigate — SOC is at or below safety floor.", inline=False),
    ]
    return _embed(f"❌ {label}", _COLOR_FAIL, fields)


def embed_waste_alert(soc: float | None, pv_w: float, load_w: float) -> dict:
    fields = [
        _f("PV output", f"{pv_w:g} W"),
        _f("Load", f"{load_w:g} W"),
    ]
    if soc is not None:
        fields.insert(0, _f("Battery SOC", f"{soc:g}%"))
    fields.append(_f(
        "Note",
        "Utility is on during daylight hours and PV can cover load. "
        "Growatt Guard did not create this state, so no auto-return was made.",
        inline=False,
    ))
    return _embed("⚠️ Utility may be wasting grid", _COLOR_WARN, fields)


def embed_topup_complete_summary(
    start_soc: float,
    end_soc: float,
    actual_min: float,
    implied_rate_w: float,
    config_rate_w: float,
    avg_rate_w: float | None = None,
    reading_count: int = 1,
) -> dict:
    from growatt_guard.growatt_api import format_duration_minutes
    rate_str = f"{implied_rate_w:.0f} W"
    fields = [
        _f("SOC", f"{start_soc:.0f}% → {end_soc:.0f}% (+{end_soc - start_soc:.0f}%)"),
        _f("Duration", format_duration_minutes(actual_min)),
        _f("Implied charge rate", rate_str),
    ]
    if avg_rate_w is not None and reading_count >= 2:
        tip = f"{avg_rate_w:.0f} W ({reading_count} readings)"
        if config_rate_w > 0:
            diff_pct = (avg_rate_w - config_rate_w) / config_rate_w * 100
            if abs(diff_pct) >= 10:
                tip += f" — consider updating BATTERY_CHARGE_RATE_W={avg_rate_w:.0f}"
        fields.append(_f("Avg charge rate", tip, inline=False))
    elif config_rate_w > 0:
        diff_pct = (implied_rate_w - config_rate_w) / config_rate_w * 100
        if abs(diff_pct) >= 10:
            fields.append(_f("Tip", f"Consider BATTERY_CHARGE_RATE_W={implied_rate_w:.0f} (configured {config_rate_w:g} W)", inline=False))
    return _embed("✅ Auto-topup complete", _COLOR_OK, fields)
