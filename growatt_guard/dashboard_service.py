from __future__ import annotations

import datetime as dt
import http.server
import json
import logging
import socketserver
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Any

from growatt_guard.load_learning import resolve_timezone
from growatt_guard.dashboard import (
    BASE_DIR,
    MIN_DASHBOARD_REFRESH_MINUTES,
    append_dashboard_metric_snapshot,
    build_dashboard_data_payload,
    build_dashboard_html,
    dashboard_freshness,
    read_dashboard_metrics_history,
)
from growatt_guard.dashboard_assets import (
    DASHBOARD_ICON_180,
    DASHBOARD_ICON_192,
    DASHBOARD_ICON_512,
    DASHBOARD_ICON_MASKABLE_512,
    DASHBOARD_ICON_SVG,
    DASHBOARD_MANIFEST,
)
from growatt_guard.daily_generation import read_daily_generation
from growatt_guard.dashboard_control import (
    build_control_state,
    execute_control_action,
)
from growatt_guard.dashboard_render_components import _render_utility_units_panel
from growatt_guard.exceptions import GrowattGuardError
from growatt_guard.forecast_calibration import (
    apply_weather_adjustment,
    summarize_pv_remaining_fraction,
    update_forecast_calibration,
)
from growatt_guard.growatt_api import load_context, track_device_reporting
from growatt_guard.load_profile import LOAD_PROFILE_HISTORY_DAYS
from growatt_guard.notifications import (
    notify_failure,
    record_pvoutput_failure,
    record_pvoutput_success,
    send_discord_message,
)
from growatt_guard.pvoutput import publish_pvoutput_status_from_status
from growatt_guard.schedule import (
    build_profiles_payload,
    load_schedule_document,
    validate_schedule,
    validate_schedule_overrides,
)
from growatt_guard.state import (
    clear_dashboard_stale_alert_state,
    read_dashboard_stale_alert_state,
    utc_now,
    write_dashboard_stale_alert_state,
    write_schedule_profile_state,
)
from growatt_guard.topup_status import collect_topup_status
from growatt_guard.topup import next_morning_preserve_target_soc
from growatt_guard.utility_units import (
    build_utility_report,
    format_energy_rate,
    format_money,
    read_utility_tariff,
    read_utility_units,
    record_reading,
    record_topup,
    record_utility_tariff,
)
from growatt_guard.weather import (
    choose_preserve_threshold,
    get_pv_forecast,
    hours_until_next_sunrise,
)

def resolve_dashboard_output(output: str) -> Path:
    output_path = Path(output)
    if not output_path.is_absolute():
        output_path = BASE_DIR / output_path
    return output_path


def resolve_dashboard_json_output(output_path: Path) -> Path:
    return output_path.with_suffix(".json")


def _write_json_atomic(output_path: Path, payload: dict[str, Any]) -> None:
    tmp = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=output_path.parent,
        prefix=".dash_tmp_", suffix=".json", delete=False,
    )
    try:
        json.dump(payload, tmp, indent=2, sort_keys=True, default=lambda o: o.isoformat() if isinstance(o, (dt.datetime, dt.date)) else str(o))
        tmp.write("\n")
        tmp.flush()
        tmp.close()
        Path(tmp.name).replace(output_path)
    except Exception:
        Path(tmp.name).unlink(missing_ok=True)
        raise


def write_dashboard_from_status(config: Any, status: dict[str, Any], output: str) -> Path:
    from growatt_guard.weather import hours_until_next_sunset
    from growatt_guard.state import read_utility_hold_state
    schedule = validate_schedule()
    overrides = validate_schedule_overrides(schedule)
    threshold_decision = choose_preserve_threshold(config)
    hrs_to_sunrise: float | None = None
    hrs_to_sunset: float | None = None
    try:
        hrs_to_sunrise = hours_until_next_sunrise(config)
    except Exception:  # noqa: BLE001
        pass
    try:
        hrs_to_sunset = hours_until_next_sunset(config)
    except Exception:  # noqa: BLE001
        pass
    morning_target_soc = next_morning_preserve_target_soc(config, hrs_to_sunrise)
    planner_target_soc = config.auto_topup_target_soc
    if morning_target_soc is not None:
        planner_target_soc = max(planner_target_soc, morning_target_soc)
    output_path = resolve_dashboard_output(output)
    append_dashboard_metric_snapshot(
        status,
        now=dt.datetime.now().astimezone(),
        tz=resolve_timezone(config.weather_timezone),
    )
    metrics_history = read_dashboard_metrics_history()
    load_profile_history = read_dashboard_metrics_history(days=LOAD_PROFILE_HISTORY_DAYS)
    remaining_shape = summarize_pv_remaining_fraction(metrics_history)
    pv_forecast = get_pv_forecast(
        config,
        remaining_fraction=(
            remaining_shape["remaining_fraction"] if remaining_shape else None
        ),
    )
    topup_status = collect_topup_status(config, status=status)
    calibration = update_forecast_calibration(
        pv_forecast,
        metrics_history,
        current_performance_ratio=config.panel_performance_ratio,
        sunny_threshold_kwh_m2=config.auto_topup_solar_skip_kwh_m2,
    )
    if pv_forecast is not None:
        pv_forecast["calibration"] = calibration
        apply_weather_adjustment(pv_forecast, calibration)
    json_payload = build_dashboard_data_payload(
        status, schedule, overrides, threshold_decision, config.dashboard_stale_minutes,
        config.battery_capacity_wh, config.battery_bms_cutoff_soc,
        hrs_to_sunrise, config.battery_charge_rate_w,
        planner_target_soc,
        config.auto_topup_solar_skip_min_margin_minutes,
        config.auto_topup_headroom_soc,
        metrics_history,
        hours_to_sunset=hrs_to_sunset,
        pv_forecast=pv_forecast,
        min_sbu_return_soc=config.min_sbu_return_soc,
        topup_status=topup_status,
        auto_topup_min_minutes=config.auto_topup_min_minutes,
        tonight_floor_soc=config.auto_topup_sunrise_floor_soc,
        tonight_comfortable_soc=45.0,
        load_profile_history=load_profile_history,
        auto_topup_recency_blend_weight=config.auto_topup_recency_blend_weight,
    )
    html_content = build_dashboard_html(json_payload)
    # Atomic write: temp file in same directory then rename to avoid serving
    # a partially written file when the browser auto-refreshes mid-write.
    tmp = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=output_path.parent,
        prefix=".dash_tmp_", suffix=".html", delete=False,
    )
    try:
        tmp.write(html_content)
        tmp.flush()
        tmp.close()
        Path(tmp.name).replace(output_path)
    except Exception:
        Path(tmp.name).unlink(missing_ok=True)
        raise
    _write_json_atomic(resolve_dashboard_json_output(output_path), json_payload)
    return output_path


def write_dashboard(config: Any, output: str) -> Path:
    _, _, status = load_context(config)
    return write_dashboard_from_status(config, status, output)


def command_dashboard(config: Any, output: str) -> int:
    output_path = write_dashboard(config, output)
    print(f"Wrote dashboard to {output_path}")
    return 0


def command_dashboard_refresh(config: Any, output: str, interval_minutes: float, once: bool = False) -> int:
    if not once and interval_minutes < MIN_DASHBOARD_REFRESH_MINUTES:
        raise GrowattGuardError(
            f"--interval-minutes must be at least {MIN_DASHBOARD_REFRESH_MINUTES} to avoid Growatt API overuse."
        )

    while True:
        try:
            output_path = write_dashboard(config, output)
        except Exception as exc:  # noqa: BLE001 - keep refresh service alive after transient failures
            logging.exception("Dashboard refresh failed")
            if once:
                raise
            notify_failure(config, "dashboard-refresh", str(exc))
        else:
            message = f"Dashboard refreshed: {output_path}"
            logging.info(message)
            print(message, flush=True)
            if once:
                return 0
        time.sleep(interval_minutes * 60)


def refresh_observability_once(config: Any, output: str) -> dict[str, Any]:
    _, _, status = load_context(config)
    # This loop is the most frequent Growatt reader (every refresh interval), so
    # it is where a device that stops reporting is caught and acknowledged first.
    track_device_reporting(config, "observability-refresh", status)
    output_path = write_dashboard_from_status(config, status, output)
    try:
        pvoutput_ok, pvoutput_message = publish_pvoutput_status_from_status(config, status)
    except Exception as exc:  # noqa: BLE001 - dashboard refresh should survive PVOutput issues
        logging.exception("PVOutput step failed during observability refresh")
        pvoutput_ok = False
        pvoutput_message = f"PVOutput failed: {exc}"
    return {
        "dashboard_path": output_path,
        "pvoutput_ok": pvoutput_ok,
        "pvoutput_message": pvoutput_message,
    }


def command_observability_refresh(config: Any, output: str, interval_minutes: float, loop: bool = False) -> int:
    if loop and interval_minutes < MIN_DASHBOARD_REFRESH_MINUTES:
        raise GrowattGuardError(
            f"--interval-minutes must be at least {MIN_DASHBOARD_REFRESH_MINUTES} to avoid Growatt API overuse."
        )

    while True:
        try:
            result = refresh_observability_once(config, output)
        except Exception as exc:  # noqa: BLE001 - keep loop service alive after transient failures
            logging.exception("Observability refresh failed")
            if not loop:
                raise
            notify_failure(config, "observability-refresh", str(exc))
        else:
            message = (
                f"Observability refreshed: dashboard={result['dashboard_path']}; "
                f"{result['pvoutput_message']}"
            )
            logging.info(message)
            print(message, flush=True)
            if not result["pvoutput_ok"]:
                logging.error("%s", result["pvoutput_message"])
                if not loop:
                    raise GrowattGuardError(str(result["pvoutput_message"]))
                record_pvoutput_failure(config, str(result["pvoutput_message"]))
            elif config.pvoutput_enabled:
                record_pvoutput_success(config)
            if not loop:
                return 0
        time.sleep(interval_minutes * 60)


def command_dashboard_stale_alert(config: Any, output: str, max_age_minutes: float | None = None) -> int:
    stale_minutes = max_age_minutes if max_age_minutes is not None else config.dashboard_stale_minutes
    output_path = resolve_dashboard_output(output)
    freshness = dashboard_freshness(output_path, stale_minutes)
    state = read_dashboard_stale_alert_state()

    if freshness["stale"]:
        message = (
            "Growatt dashboard refresh is stale.\n"
            f"Dashboard file: `{freshness['path']}`.\n"
            f"Reason: {freshness['reason']}.\n"
            f"Stale threshold: `{stale_minutes:g}` minutes."
        )
        if state and state.get("active"):
            if not state.get("notified") and config.discord_webhook_url and config.discord_notify_failure:
                if not send_discord_message(config, message):
                    raise GrowattGuardError("Dashboard stale alert could not be sent to Discord.")
                state["notified"] = True
                state["last_alert_at"] = utc_now().isoformat()
                write_dashboard_stale_alert_state(state)
            print(f"Dashboard stale alert already active: {freshness['reason']}.")
            return 0

        notified = False
        if config.discord_webhook_url and config.discord_notify_failure:
            if not send_discord_message(config, message):
                raise GrowattGuardError("Dashboard stale alert could not be sent to Discord.")
            notified = True

        write_dashboard_stale_alert_state(
            {
                "active": True,
                "notified": notified,
                "first_detected_at": utc_now().isoformat(),
                "last_alert_at": utc_now().isoformat() if notified else "",
                "path": freshness["path"],
                "reason": freshness["reason"],
                "stale_minutes": stale_minutes,
            }
        )
        print(f"Dashboard stale alert {'sent' if notified else 'recorded'}: {freshness['reason']}.")
        return 0

    if state and state.get("active"):
        clear_dashboard_stale_alert_state()
        message = (
            "Growatt dashboard refresh recovered.\n"
            f"Dashboard file is fresh again: {freshness['reason']}."
        )
        if state.get("notified") and config.discord_webhook_url and config.discord_notify_failure:
            send_discord_message(config, message)
        print(f"Dashboard stale alert cleared: {freshness['reason']}.")
        return 0

    print(f"Dashboard freshness OK: {freshness['reason']}.")
    return 0


def dashboard_asset_for_path(output_path: Path, request_path: str) -> tuple[int, str, bytes] | None:
    parsed_path = urllib.parse.urlsplit(request_path).path
    if parsed_path in {"/", "/dashboard.html"}:
        if not output_path.exists():
            body = (
                "<!doctype html><html><body><h1>Growatt Dashboard</h1>"
                "<p>Dashboard has not been generated yet.</p></body></html>"
            ).encode("utf-8")
            return 503, "text/html; charset=utf-8", body
        return 200, "text/html; charset=utf-8", output_path.read_bytes()

    if parsed_path == "/dashboard.json":
        json_path = resolve_dashboard_json_output(output_path)
        if not json_path.exists():
            body = json.dumps(
                {
                    "error": "dashboard_json_not_generated",
                    "message": "dashboard.json has not been generated yet.",
                },
                separators=(",", ":"),
            ).encode("utf-8")
            return 503, "application/json; charset=utf-8", body
        return 200, "application/json; charset=utf-8", json_path.read_bytes()

    packaged_assets = {
        "/manifest.webmanifest": ("application/manifest+json; charset=utf-8", DASHBOARD_MANIFEST),
        "/dashboard-icon.svg": ("image/svg+xml; charset=utf-8", DASHBOARD_ICON_SVG),
        "/dashboard-icon-180.png": ("image/png", DASHBOARD_ICON_180),
        "/dashboard-icon-192.png": ("image/png", DASHBOARD_ICON_192),
        "/dashboard-icon-512.png": ("image/png", DASHBOARD_ICON_512),
        "/dashboard-icon-maskable-512.png": ("image/png", DASHBOARD_ICON_MASKABLE_512),
    }
    if parsed_path in packaged_assets:
        content_type, body = packaged_assets[parsed_path]
        return 200, content_type, body

    return None


def _utility_units_payload() -> dict[str, Any]:
    """Current meter panel, re-read from the ledger without a Growatt call."""
    try:
        tz = resolve_timezone(validate_schedule().get("timezone"))
    except (GrowattGuardError, OSError, ValueError):
        tz = None
    report = build_utility_report(
        read_utility_units(),
        tz=tz,
        daily_rows=read_daily_generation(),
        tariff_rates=read_utility_tariff(),
    )
    return {"report": report, "html": _render_utility_units_panel(report)}


def _form_number(
    form: dict[str, list[str]], key: str, label: str, *, optional: bool = False
) -> float | None:
    raw = (form.get(key) or [""])[0].strip()
    if not raw:
        if optional:
            return None
        raise GrowattGuardError(f"Enter a number for the {label}.")
    try:
        return float(raw)
    except ValueError as exc:
        raise GrowattGuardError(f"Enter a number for the {label}.") from exc


def utility_units_form_result(form: dict[str, list[str]]) -> tuple[int, dict[str, Any]]:
    """Record one dashboard meter entry and return the refreshed panel."""
    kind = (form.get("kind") or [""])[0].strip()
    try:
        if kind == "reading":
            event = record_reading(_form_number(form, "balance", "meter balance"))
            message = f"Recorded reading: {event['balance']:g} units."
        elif kind == "topup":
            event = record_topup(
                _form_number(form, "units", "units bought"),
                cost=_form_number(form, "cost", "cost", optional=True),
            )
            message = f"Recorded top-up: {event['units']:g} units."
        elif kind == "tariff":
            rate = _form_number(form, "rate", "tariff rate")
            fixed = _form_number(form, "fixed", "monthly fixed charge")
            effective = (form.get("from") or [""])[0].strip() or dt.date.today().isoformat()
            record_utility_tariff(
                rate,
                fixed,
                from_date=effective,
                note=(form.get("note") or [""])[0],
            )
            message = (
                f"Recorded tariff from {effective}: {format_energy_rate(rate)} · "
                f"fixed {format_money(fixed)}/month."
            )
        else:
            raise GrowattGuardError("Choose a meter reading, a top-up or a tariff.")
    except GrowattGuardError as exc:
        return 400, {"error": "invalid_entry", "message": str(exc)}
    payload = _utility_units_payload()
    payload["message"] = message
    return 200, payload


def make_dashboard_handler(output_path: Path, config: Any = None):
    class DashboardHandler(http.server.BaseHTTPRequestHandler):
        def _send_json(self, status_code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
            parsed_path = urllib.parse.urlsplit(self.path).path
            if parsed_path == "/api/profile":
                try:
                    self._send_json(200, build_profiles_payload())
                except (GrowattGuardError, OSError, ValueError) as exc:
                    logging.warning("Dashboard profile read failed: %s", exc)
                    self._send_json(
                        500,
                        {"error": "profile_unavailable", "message": str(exc)},
                    )
                return
            if parsed_path == "/api/utility-units":
                try:
                    self._send_json(200, _utility_units_payload())
                except (GrowattGuardError, OSError, ValueError) as exc:
                    logging.warning("Dashboard utility units read failed: %s", exc)
                    self._send_json(
                        500,
                        {"error": "utility_units_unavailable", "message": str(exc)},
                    )
                return
            if parsed_path == "/api/control":
                try:
                    self._send_json(200, build_control_state(config))
                except (GrowattGuardError, OSError, ValueError) as exc:
                    logging.warning("Dashboard control state read failed: %s", exc)
                    self._send_json(
                        500,
                        {"error": "control_state_unavailable", "message": str(exc)},
                    )
                return

            asset = dashboard_asset_for_path(output_path, self.path)
            if asset is None:
                self.send_error(404)
                return
            status_code, content_type, body = asset
            self.send_response(status_code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
            parsed_path = urllib.parse.urlsplit(self.path).path
            if parsed_path not in {"/profile", "/api/utility-units", "/api/control"}:
                self.send_error(404)
                return

            origin = self.headers.get("Origin", "")
            host = self.headers.get("Host", "")
            if origin and urllib.parse.urlsplit(origin).netloc != host:
                self.send_error(403, "Cross-origin request rejected")
                return

            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                length = 0
            if length <= 0 or length > 4096:
                self.send_error(400, "Invalid form body")
                return

            form = urllib.parse.parse_qs(
                self.rfile.read(length).decode("utf-8", "replace"),
                keep_blank_values=True,
            )
            if parsed_path == "/api/utility-units":
                try:
                    status_code, payload = utility_units_form_result(form)
                except (OSError, ValueError) as exc:
                    logging.warning("Dashboard utility units write failed: %s", exc)
                    self._send_json(
                        500,
                        {"error": "utility_units_write_failed", "message": "Could not record that entry."},
                    )
                    return
                if status_code == 200:
                    logging.info("Dashboard recorded utility units: %s", payload.get("message"))
                self._send_json(status_code, payload)
                return
            if parsed_path == "/api/control":
                status_code, payload = execute_control_action(form, config)
                if status_code == 200:
                    logging.info("Dashboard control action %s: %s", payload.get("action"), payload.get("message"))
                self._send_json(status_code, payload)
                return

            name = (form.get("name") or [""])[0].strip()
            try:
                document = load_schedule_document()
                profiles = document.get("profiles") or {}
                if not name or name not in profiles:
                    self.send_error(400, "Unknown schedule profile")
                    return
                write_schedule_profile_state(name, "dashboard toggle")
            except (GrowattGuardError, OSError, ValueError) as exc:
                logging.warning("Dashboard profile switch failed: %s", exc)
                self.send_error(500, "Profile switch failed")
                return

            logging.info("Dashboard switched schedule profile to %s", name)
            self.send_response(303)
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - BaseHTTPRequestHandler API
            logging.info("Dashboard server: " + format, *args)

    return DashboardHandler


def command_serve_dashboard(config: Any, host: str, port: int, output: str) -> int:
    output_path = resolve_dashboard_output(output)
    handler = make_dashboard_handler(output_path, config=config)

    class ReusableThreadingTCPServer(socketserver.ThreadingTCPServer):
        allow_reuse_address = True

    with ReusableThreadingTCPServer((host, port), handler) as server:
        print(f"Serving {output_path} at http://{host}:{port}/dashboard.html", flush=True)
        server.serve_forever()
    return 0
