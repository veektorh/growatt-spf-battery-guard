from __future__ import annotations

import datetime as dt
import logging
import math
import re
import subprocess
import sys
from typing import Any

from growatt_guard.config import Config
from growatt_guard.discord_control import MAX_PAUSE_HOURS, finalize_topup_state_after_sbu, trim_output
from growatt_guard.exceptions import GrowattGuardError
from growatt_guard.outage_days import read_outage_days_state
from growatt_guard.paths import DATA_HOME
from growatt_guard.state import (
    battery_alert_is_muted,
    clear_battery_alert_mute,
    clear_topup_state,
    clear_utility_hold_state,
    clear_waste_alert_mute,
    pause_message,
    read_pause_state,
    read_topup_state,
    read_utility_hold_state,
    topup_is_active,
    utc_now,
    utility_hold_ownership,
    waste_alert_is_muted,
    waste_alert_is_snoozed,
    write_battery_alert_mute,
    write_utility_hold_state,
    write_waste_alert_mute,
)

DEFAULT_TOPUP_MAX_MINUTES = 180
DEFAULT_CONTROL_TIMEOUT_SECONDS = 120
ALLOWED_OUTAGE_MODES = {"auto", "all", "weekdays"}
ALLOWED_ALERT_TARGETS = {"battery", "waste", "both"}
ALLOWED_SNOOZE_DURATIONS = {"30m", "2h", "today"}
_SOC_RE = re.compile(r"soc=(\d+(?:\.\d+)?)")


def _topup_max_minutes(config: Config | None) -> int:
    value = getattr(config, "discord_topup_max_minutes", None)
    if isinstance(value, (int, float)) and value > 0:
        return int(value)
    return DEFAULT_TOPUP_MAX_MINUTES


def run_guard_cli(tokens: list[str], *, timeout_seconds: int = DEFAULT_CONTROL_TIMEOUT_SECONDS) -> tuple[int, str]:
    """Run an allowlisted Growatt Guard CLI command as a subprocess."""
    try:
        completed = subprocess.run(
            [sys.executable, "-m", "growatt_guard", *tokens],
            cwd=str(DATA_HOME),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 124, f"Command timed out after {timeout_seconds} seconds."
    except OSError as exc:
        return 1, f"Could not run command: {exc}"
    return int(completed.returncode or 0), trim_output(completed.stdout or "", 1600)


def build_control_state(config: Config | None = None) -> dict[str, Any]:
    """Read local control state for the dashboard Controls panel (no Growatt API calls)."""
    pause_state = read_pause_state()
    outage_state = read_outage_days_state()
    outage_mode = str((outage_state or {}).get("mode") or "auto")
    topup_state = read_topup_state()
    hold_state = read_utility_hold_state()
    ownership = utility_hold_ownership()
    active_topup = bool(topup_is_active() or ownership in ("owned", "adopted"))

    topup_reason = None
    topup_target_soc = None
    if isinstance(hold_state, dict):
        topup_reason = hold_state.get("reason")
        topup_target_soc = hold_state.get("target_soc")
    if not topup_reason and isinstance(topup_state, dict):
        topup_reason = topup_state.get("reason")

    return {
        "paused": pause_state is not None,
        "pause_message": pause_message(pause_state) if pause_state else None,
        "outage_days_mode": outage_mode,
        "topup_active": active_topup,
        "utility_hold_ownership": ownership,
        "topup_reason": topup_reason,
        "topup_target_soc": topup_target_soc,
        "battery_alert_muted": bool(battery_alert_is_muted()),
        "waste_alert_muted": bool(waste_alert_is_muted()),
        "waste_alert_snoozed": bool(waste_alert_is_snoozed()),
        "max_pause_hours": int(MAX_PAUSE_HOURS),
        "topup_max_minutes": _topup_max_minutes(config),
    }


def _form_str(form: dict[str, list[str]], key: str, default: str = "") -> str:
    return (form.get(key) or [default])[0].strip()


def _form_optional_float(form: dict[str, list[str]], key: str, label: str) -> float | None:
    raw = _form_str(form, key)
    if not raw:
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise GrowattGuardError(f"Enter a valid number for {label}.") from exc
    if not math.isfinite(value):
        raise GrowattGuardError(f"Enter a valid number for {label}.")
    return value


def _form_optional_int(form: dict[str, list[str]], key: str, label: str) -> int | None:
    raw = _form_str(form, key)
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError as exc:
        raise GrowattGuardError(f"Enter a whole number for {label}.") from exc


def _cli_result(
    action: str,
    tokens: list[str],
    *,
    config: Config | None,
    timeout_seconds: int = DEFAULT_CONTROL_TIMEOUT_SECONDS,
    reload_recommended: bool = False,
) -> tuple[int, dict[str, Any]]:
    rc, output = run_guard_cli(tokens, timeout_seconds=timeout_seconds)
    ok = rc == 0
    first_line = next((line.strip() for line in output.splitlines() if line.strip()), "")
    message = first_line or ("Done." if ok else f"Command failed (exit {rc}).")
    return (200 if ok else 500), {
        "ok": ok,
        "action": action,
        "message": message,
        "output": output,
        "reload": reload_recommended and ok,
        "state": build_control_state(config),
    }


def _handle_topup_start(
    form: dict[str, list[str]],
    config: Config | None,
) -> tuple[int, dict[str, Any]]:
    minutes = _form_optional_int(form, "minutes", "minutes") or 0
    target_soc = _form_optional_int(form, "target_soc", "target SOC") or 0
    max_minutes = _topup_max_minutes(config)

    if minutes > 0 and target_soc > 0:
        raise GrowattGuardError("Enter either minutes or target SOC, not both.")
    if minutes <= 0 and target_soc <= 0:
        raise GrowattGuardError(f"Enter either minutes (1–{max_minutes}) or target SOC (1–100).")

    if topup_is_active() or utility_hold_ownership() in ("owned", "adopted"):
        active = read_topup_state()
        active_reason = active.get("reason", "active Guard hold") if isinstance(active, dict) else "active Guard hold"
        raise GrowattGuardError(f"A top-up is already in progress ({active_reason}). Cancel it first.")

    effective_minutes = minutes
    current_soc: float | None = None
    if target_soc > 0:
        if target_soc > 100:
            raise GrowattGuardError("Target SOC must be between 1 and 100.")
        capacity_wh = getattr(config, "battery_capacity_wh", 0.0) or 0.0
        charge_rate_w = getattr(config, "battery_charge_rate_w", 0.0) or 0.0
        if capacity_wh <= 0 or charge_rate_w <= 0:
            raise GrowattGuardError(
                "Target SOC requires BATTERY_CAPACITY_WH and BATTERY_CHARGE_RATE_W to be configured."
            )
        rc, out = run_guard_cli(["status"], timeout_seconds=60)
        match = _SOC_RE.search(out)
        if rc != 0 or not match:
            return 500, {
                "ok": False,
                "action": "topup_start",
                "message": "Could not read current SOC from status. Try again.",
                "output": out,
                "state": build_control_state(config),
            }
        current_soc = float(match.group(1))
        if target_soc <= current_soc:
            raise GrowattGuardError(
                f"Battery is already at {current_soc:.0f}% — target {target_soc}% is already met."
            )
        needed_wh = (target_soc - current_soc) / 100.0 * capacity_wh
        effective_minutes = max(1, round(needed_wh / charge_rate_w * 60))
        if effective_minutes > max_minutes:
            effective_minutes = max_minutes
    elif minutes > max_minutes:
        raise GrowattGuardError(f"Minutes must be between 1 and {max_minutes}.")

    reason = f"Dashboard top-up for {effective_minutes} minute(s)"
    completion_policy = "soc" if target_soc > 0 else "time"
    now_utc = utc_now()
    max_expiry = (
        now_utc + dt.timedelta(minutes=effective_minutes * 1.2 + 15)
        if completion_policy == "soc"
        else now_utc + dt.timedelta(minutes=effective_minutes)
    )
    pause_minutes = max(1, math.ceil((max_expiry - now_utc).total_seconds() / 60))
    write_utility_hold_state(
        ownership="owned",
        target_soc=float(target_soc) if target_soc > 0 else None,
        max_expiry=max_expiry,
        start_soc=current_soc if target_soc > 0 else None,
        completion_policy=completion_policy,
        minutes=effective_minutes,
        reason=reason,
    )

    pause_rc, pause_out = run_guard_cli(
        ["pause", "--hours", f"{pause_minutes / 60:.4f}", "--reason", reason],
        timeout_seconds=60,
    )
    if pause_rc != 0:
        clear_utility_hold_state()
        clear_topup_state()
        return 500, {
            "ok": False,
            "action": "topup_start",
            "message": "Top-up pause failed; aborted before switching mode.",
            "output": pause_out,
            "state": build_control_state(config),
        }

    utility_rc, utility_out = run_guard_cli(
        ["force-utility", "--reason", reason],
        timeout_seconds=90,
    )
    if utility_rc != 0:
        run_guard_cli(["resume"], timeout_seconds=60)
        return 500, {
            "ok": False,
            "action": "topup_start",
            "message": "Utility switch failed; top-up hold preserved for safety. Check inverter mode.",
            "output": utility_out,
            "state": build_control_state(config),
        }

    hint = (
        f"~{effective_minutes} min ({current_soc:.0f}% -> {target_soc}%)"
        if target_soc > 0 and current_soc is not None
        else f"{effective_minutes} min"
    )
    return 200, {
        "ok": True,
        "action": "topup_start",
        "message": f"Top-up started ({hint}).",
        "output": utility_out,
        "reload": True,
        "state": build_control_state(config),
    }


def _handle_topup_cancel(config: Config | None) -> tuple[int, dict[str, Any]]:
    if not topup_is_active() and utility_hold_ownership() not in ("owned", "adopted"):
        raise GrowattGuardError("No active top-up to cancel.")
    resume_rc, resume_out = run_guard_cli(["resume"], timeout_seconds=60)
    sbu_rc, sbu_out = run_guard_cli(["return-sbu"], timeout_seconds=90)
    cleared = finalize_topup_state_after_sbu(resume_rc, sbu_rc)
    combined = "\n".join(part for part in (resume_out, sbu_out) if part).strip()
    if not cleared:
        return 500, {
            "ok": False,
            "action": "topup_cancel",
            "message": "Cancellation state preserved: SBU cleanup did not clear Utility ownership.",
            "output": combined,
            "state": build_control_state(config),
        }
    return 200, {
        "ok": True,
        "action": "topup_cancel",
        "message": "Top-up cancelled and returned to SBU.",
        "output": combined,
        "reload": True,
        "state": build_control_state(config),
    }


def execute_control_action(
    form: dict[str, list[str]],
    config: Config | None = None,
) -> tuple[int, dict[str, Any]]:
    """Validate and execute one allowlisted dashboard control action."""
    action = _form_str(form, "action").lower()
    try:
        if action == "refresh":
            return _cli_result(
                action,
                ["observability-refresh"],
                config=config,
                timeout_seconds=120,
                reload_recommended=True,
            )

        if action == "pause":
            hours = _form_optional_float(form, "hours", "pause hours")
            if hours is None or hours <= 0 or hours > MAX_PAUSE_HOURS:
                raise GrowattGuardError(f"Pause hours must be between 0 and {MAX_PAUSE_HOURS:g}.")
            reason = _form_str(form, "reason") or "Dashboard control"
            return _cli_result(
                action,
                ["pause", "--hours", f"{hours:g}", "--reason", reason],
                config=config,
                timeout_seconds=60,
            )

        if action == "resume":
            return _cli_result(action, ["resume"], config=config, timeout_seconds=60)

        if action == "outage_days":
            mode = _form_str(form, "mode").lower()
            if mode not in ALLOWED_OUTAGE_MODES:
                raise GrowattGuardError("Choose auto, all, or weekdays for outage days.")
            reason = _form_str(form, "reason") or "Dashboard control"
            return _cli_result(
                action,
                ["set-outage-days", mode, "--reason", reason],
                config=config,
                timeout_seconds=60,
            )

        if action == "sbu":
            return _cli_result(
                action,
                ["return-sbu"],
                config=config,
                timeout_seconds=90,
                reload_recommended=True,
            )

        if action == "utility":
            reason = _form_str(form, "reason") or "Dashboard control"
            return _cli_result(
                action,
                ["force-utility", "--reason", reason],
                config=config,
                timeout_seconds=90,
                reload_recommended=True,
            )

        if action == "preserve":
            return _cli_result(
                action,
                ["preserve-battery"],
                config=config,
                timeout_seconds=90,
                reload_recommended=True,
            )

        if action == "topup_start":
            return _handle_topup_start(form, config)

        if action == "topup_cancel":
            return _handle_topup_cancel(config)

        if action == "adopt_utility":
            target_soc = _form_optional_int(form, "target_soc", "target SOC")
            if target_soc is None or target_soc < 1 or target_soc > 100:
                raise GrowattGuardError("Target SOC must be between 1 and 100.")
            return _cli_result(
                action,
                ["adopt-utility", str(target_soc)],
                config=config,
                timeout_seconds=90,
                reload_recommended=True,
            )

        if action == "snooze_waste":
            duration = _form_str(form, "duration").lower() or "today"
            if duration not in ALLOWED_SNOOZE_DURATIONS:
                raise GrowattGuardError("Choose 30m, 2h, or today to snooze waste alerts.")
            return _cli_result(
                action,
                ["snooze-waste", duration],
                config=config,
                timeout_seconds=60,
            )

        if action == "mute_alert":
            target = _form_str(form, "target").lower()
            if target not in ALLOWED_ALERT_TARGETS:
                raise GrowattGuardError("Choose battery, waste, or both.")
            muted: list[str] = []
            if target in ("battery", "both"):
                write_battery_alert_mute()
                muted.append("battery alert")
            if target in ("waste", "both"):
                write_waste_alert_mute()
                muted.append("waste alert")
            return 200, {
                "ok": True,
                "action": action,
                "message": f"Muted {' and '.join(muted)}.",
                "output": "",
                "state": build_control_state(config),
            }

        if action == "unmute_alert":
            target = _form_str(form, "target").lower()
            if target not in ALLOWED_ALERT_TARGETS:
                raise GrowattGuardError("Choose battery, waste, or both.")
            unmuted: list[str] = []
            if target in ("battery", "both"):
                clear_battery_alert_mute()
                unmuted.append("battery alert")
            if target in ("waste", "both"):
                clear_waste_alert_mute()
                unmuted.append("waste alert")
            return 200, {
                "ok": True,
                "action": action,
                "message": f"Re-enabled {' and '.join(unmuted)}.",
                "output": "",
                "state": build_control_state(config),
            }

        raise GrowattGuardError(f"Unknown control action: {action or '(missing)'}.")
    except GrowattGuardError as exc:
        return 400, {
            "ok": False,
            "action": action,
            "error": "invalid_control_action",
            "message": str(exc),
            "state": build_control_state(config),
        }
    except Exception as exc:  # noqa: BLE001 - return clean JSON error to UI
        logging.warning("Dashboard control action %r failed: %s", action, exc)
        return 500, {
            "ok": False,
            "action": action,
            "error": "control_action_failed",
            "message": str(exc),
            "state": build_control_state(config),
        }
