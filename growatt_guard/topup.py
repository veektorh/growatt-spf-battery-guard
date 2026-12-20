from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from growatt_guard.audit import append_mode_audit, find_overdue_unclosed_topup
from growatt_guard.config import Config
from growatt_guard.exceptions import GrowattGuardError
from growatt_guard.growatt_api import (
    describe_status_output_source,
    estimate_topup_for_sunrise,
    extract_first_metric,
    extract_completion_soc,
    extract_protective_soc,
    extract_soc,
    extract_spf_output_source,
    load_context,
    parse_number,
    set_mode,
)
from growatt_guard.modes import command_return_sbu, ensure_device_reporting
from growatt_guard.schedule import (
    effective_schedule_jobs_on_date,
    schedule_timezone,
    validate_schedule,
    validate_schedule_overrides,
)
from growatt_guard.dashboard_metrics import read_dashboard_metrics_history
from growatt_guard.load_learning import resolve_timezone
from growatt_guard.load_profile import LOAD_PROFILE_HISTORY_DAYS, planning_night_load
from growatt_guard.notifications import (
    embed_auto_topup_started,
    embed_topup_below_target,
    embed_topup_complete_summary,
    embed_topup_failed_low,
    embed_topup_skipped_sunny,
    embed_topup_soc_complete,
    embed_topup_soc_started,
    send_discord_embed,
)
from growatt_guard.pause import command_pause, command_resume, run_with_command_lock
from growatt_guard.topup_status import learned_charge_rate
from growatt_guard.state import (
    append_charge_rate_reading,
    append_discharge_rate_reading,
    clear_pause_state,
    clear_topup_state,
    clear_utility_hold_state,
    parse_utc_datetime,
    read_discharge_rate_history,
    read_pause_state,
    read_topup_state,
    read_utility_hold_state,
    topup_is_active,
    topup_skip_notification_due,
    utility_hold_ownership,
    utc_now,
    write_topup_skip_notification_state,
    write_utility_hold_state,
)
from growatt_guard.weather import choose_preserve_threshold, hours_until_next_sunrise

_TOPUP_EXPIRY_BUFFER_FACTOR = 1.2
_TOPUP_EXPIRY_BUFFER_MIN_MINUTES = 15.0
_LIVE_LOAD_UPLIFT_TRIGGER_FACTOR = 1.15
_LIVE_LOAD_UPLIFT_CAP_FACTOR = 1.0
_LATE_SAFETY_MIN_HOURS_TO_SUNRISE = 1.0
_LEARNED_CHARGE_RATE_MIN_SAMPLES = 5
_LEARNED_CHARGE_RATE_FLOOR_FACTOR = 0.5
_SOC_READING_RESOLUTION = 1.0


def _planning_charge_rate_w(config: Config) -> tuple[float, str]:
    """Charge rate used to size a top-up, with where it came from.

    The configured rate is the charger's rating; what the battery actually gains
    is often lower because the inverter is carrying the house load too. Sizing a
    top-up with the rating makes it too short, so the shortfall reappears and a
    second top-up starts. Plan with the measured average once there are enough
    completed top-ups, but only ever to plan slower than configured, and never
    below half of it so a few noisy samples cannot double every top-up.
    """
    configured = config.battery_charge_rate_w
    if configured <= 0:
        return configured, "configured"
    learned, samples = learned_charge_rate()
    if learned is None or samples < _LEARNED_CHARGE_RATE_MIN_SAMPLES or learned >= configured:
        return configured, "configured"
    return max(learned, configured * _LEARNED_CHARGE_RATE_FLOOR_FACTOR), f"learned from {samples} top-ups"


def _target_reached_within_resolution(end_soc: float | None, target_soc: float | None) -> bool:
    """True when the SOC reading cannot be told apart from the target.

    Targets are fractional (for example 71.98%) but the inverter reports SOC in
    whole points, so a reading of 71% may already be the target.
    """
    if end_soc is None or target_soc is None:
        return False
    return end_soc > target_soc - _SOC_READING_RESOLUTION


def _planning_load_w(live_load_w: float, learned_load_w: float | None) -> float:
    """Use learned demand without allowing a transient live spike to inflate it."""
    if learned_load_w is None:
        return live_load_w
    if live_load_w <= learned_load_w * _LIVE_LOAD_UPLIFT_TRIGGER_FACTOR:
        return learned_load_w
    return min(live_load_w, learned_load_w * _LIVE_LOAD_UPLIFT_CAP_FACTOR)


def _projected_sunrise_soc(
    soc: float,
    load_w: float,
    capacity_wh: float,
    bms_cutoff_soc: float,
    hours: float,
) -> float | None:
    """Estimated battery SOC at next sunrise given current discharge rate."""
    if capacity_wh <= 0 or hours <= 0:
        return None
    drain_soc_pct = load_w * hours / capacity_wh * 100.0
    return max(bms_cutoff_soc, soc - drain_soc_pct)


def _eta_minutes(
    current_soc: float,
    target_soc: float,
    capacity_wh: float,
    charge_rate_w: float,
) -> float | None:
    """Minutes to charge from current_soc to target_soc at charge_rate_w."""
    if capacity_wh <= 0 or charge_rate_w <= 0 or target_soc <= current_soc:
        return None
    soc_gain = target_soc - current_soc
    wh_needed = soc_gain / 100.0 * capacity_wh
    return wh_needed / charge_rate_w * 60.0


def _topup_max_expiry(eta_min: float) -> tuple[float, dt.datetime]:
    """Return (max_minutes, max_expiry_utc) given an ETA in minutes."""
    buffer = max(_TOPUP_EXPIRY_BUFFER_MIN_MINUTES, eta_min * (_TOPUP_EXPIRY_BUFFER_FACTOR - 1))
    max_min = eta_min + buffer
    return max_min, utc_now() + dt.timedelta(minutes=max_min)


def _topup_completion_target_soc(
    reserve_soc: float,
    load_w: float,
    capacity_wh: float,
    hours_to_horizon: float,
    topup_minutes: float,
) -> float:
    """SOC needed when Utility topup ends to preserve reserve_soc at horizon."""
    if capacity_wh <= 0:
        return reserve_soc
    remaining_hours = max(0.0, hours_to_horizon - topup_minutes / 60.0)
    remaining_drain_soc_pct = load_w * remaining_hours / capacity_wh * 100.0
    return min(100.0, reserve_soc + remaining_drain_soc_pct)



def _reachable_target_soc(
    target_soc: float,
    start_soc: float,
    charge_rate_w: float,
    capacity_wh: float,
    topup_minutes: float,
) -> float:
    """Lower a completion target to what the planned window can actually deliver.

    _topup_completion_target_soc answers "what SOC must this window end at to
    preserve the reserve". With the window sized from the same horizon the two
    agree exactly; once an operator bound shortens the window they do not, and a
    target nothing can reach turns every top-up into a short expiry. Record the
    reachable target and let the next check plan the remainder.
    """
    if charge_rate_w <= 0 or capacity_wh <= 0 or topup_minutes <= 0:
        return target_soc
    reachable = start_soc + charge_rate_w * (topup_minutes / 60.0) / capacity_wh * 100.0
    return min(target_soc, reachable)


def _sunrise_hours(config: Config) -> float | None:
    try:
        return hours_until_next_sunrise(config)
    except Exception:  # noqa: BLE001
        return None

def next_morning_preserve_target_soc(config: Config, hrs: float | None) -> float | None:
    """Estimate the preserve-battery threshold of the morning after this night.

    The night plan raises its sunrise target to this value when that morning
    is an outage day, so the battery reaches the 06:30 preserve at or above
    the threshold. The preserve then switches on the projection alone and its
    hold charges past the threshold by the headroom instead of completing
    exactly on it and letting the load drain the gap before the outage
    starts. The morning preserve re-decides from its own reading, so this
    estimate only sizes the overnight window. Returns None when disabled,
    when the sunrise horizon is unknown, or when the next morning has no
    scheduled outage.
    """
    if not config.auto_topup_morning_target_enabled or hrs is None or hrs <= 0:
        return None
    try:
        from growatt_guard.outage_days import today_is_outage_day

        night_tz = resolve_timezone(getattr(config, "weather_timezone", ""))
        morning = dt.datetime.now(tz=night_tz) + dt.timedelta(hours=hrs)
        if not today_is_outage_day(now=morning):
            return None
        return float(
            choose_preserve_threshold(
                config,
                today=morning.date(),
                window_start=morning,
            ).threshold
        )
    except Exception as exc:  # noqa: BLE001 - the flat target must keep the night safe
        logging.warning("Morning preserve target unavailable, using flat sunrise target: %s", exc)
        return None

def _persist_auto_topup_intent(
    config: Config,
    *,
    minutes: int,
    reason: str,
    paused_until: dt.datetime,
    start_soc: float,
    start_load_w: float,
    target_soc: float,
) -> None:
    """Persist recoverable ownership intent before changing physical inverter mode."""
    command_pause(config, minutes / 60.0, reason)
    try:
        write_utility_hold_state(
            ownership="owned",
            target_soc=target_soc,
            max_expiry=paused_until,
            start_soc=start_soc,
            completion_policy="soc",
            minutes=minutes,
            reason=reason,
            start_load_w=start_load_w,
        )
    except Exception:
        clear_utility_hold_state()
        clear_topup_state()
        clear_pause_state()
        raise


def command_auto_topup_check(config: Config) -> int:
    if not config.auto_topup_enabled:
        print("Auto-topup disabled (AUTO_TOPUP_ENABLED=false).")
        return 0

    if read_pause_state() or topup_is_active():
        print("Automation already paused or topup active; skipping auto-topup check.")
        return 0

    hrs = _sunrise_hours(config)
    if hrs is None or hrs <= 0:
        print("Sunrise unavailable or already past; skipping auto-topup.")
        return 0
    late_safety_window = (
        config.auto_topup_min_hours_to_sunrise > 0
        and hrs < config.auto_topup_min_hours_to_sunrise
    )
    if late_safety_window:
        schedule = validate_schedule()
        if not schedule.get("late_safety", True):
            profile = str(schedule.get("active_profile") or "the active profile")
            message = (
                f"Late safety top-up is off for profile {profile}; "
                f"skipping ({hrs:.1f}h to sunrise). The evening reserve top-up still runs."
            )
            logging.info(message)
            print(message)
            append_mode_audit(
                config,
                "auto-topup-check",
                action="topup-skipped-profile",
                result="ok",
                note=f"late safety disabled on {profile}; {hrs:.1f}h to sunrise",
            )
            return 0
    if late_safety_window and hrs < _LATE_SAFETY_MIN_HOURS_TO_SUNRISE:
        print(
            f"Too close to sunrise ({hrs:.1f}h < {_LATE_SAFETY_MIN_HOURS_TO_SUNRISE:g}h safety cutoff); "
            "skipping auto-topup."
        )
        return 0

    api, device, status = load_context(config)
    if ensure_device_reporting(config, "auto-topup-check", status):
        return 0
    soc_result = extract_protective_soc(status)
    if not soc_result:
        raise GrowattGuardError("Could not read SOC for auto-topup check.")
    soc, _ = soc_result
    previous_mode = describe_status_output_source(status)

    _pd = extract_first_metric(status, ("pDischarge", "pDischarge1"))
    live_load_w = parse_number(_pd[0]) if _pd else None
    if not live_load_w or live_load_w <= 0:
        print(f"Battery not discharging; no auto-topup needed.")
        return 0

    night_tz = resolve_timezone(getattr(config, "weather_timezone", ""))
    append_discharge_rate_reading(live_load_w, aggregate_nightly=True, tz=night_tz)
    history = read_discharge_rate_history()
    planned_at = dt.datetime.now().astimezone()
    learned_load_w, learned_source = planning_night_load(
        read_dashboard_metrics_history(now=planned_at, days=LOAD_PROFILE_HISTORY_DAYS),
        history,
        now=planned_at,
        hours=hrs,
        tz=night_tz,
        recency_weight=config.auto_topup_recency_blend_weight,
    )
    load_w = _planning_load_w(live_load_w, learned_load_w)
    if learned_load_w is not None:
        logging.info(
            "Planning with %.0f W from learned %.0f W (%s) and live %.0f W",
            load_w, learned_load_w, learned_source, live_load_w,
        )

    safety_floor_soc = max(
        config.battery_bms_cutoff_soc,
        config.auto_topup_sunrise_floor_soc,
    )
    projected_sunrise_soc = _projected_sunrise_soc(
        soc,
        load_w,
        config.battery_capacity_wh,
        config.battery_bms_cutoff_soc,
        hrs,
    )
    if late_safety_window and (
        projected_sunrise_soc is None or projected_sunrise_soc >= safety_floor_soc
    ):
        projected_text = (
            "unknown"
            if projected_sunrise_soc is None
            else f"{projected_sunrise_soc:.0f}%"
        )
        print(
            f"Late safety check: projected sunrise SOC {projected_text} is not below "
            f"the {safety_floor_soc:g}% floor; skipping auto-topup."
        )
        return 0

    charge_rate_w, charge_rate_source = _planning_charge_rate_w(config)
    if charge_rate_source != "configured":
        logging.info(
            "Planning with charge rate %.0f W (%s); configured %.0f W",
            charge_rate_w, charge_rate_source, config.battery_charge_rate_w,
        )
    survival_topup_min_f = estimate_topup_for_sunrise(
        soc, load_w, config.battery_capacity_wh, config.battery_bms_cutoff_soc,
        charge_rate_w, hrs,
    )
    margin_minutes = max(0.0, config.auto_topup_solar_skip_min_margin_minutes)
    margin_topup_min_f = estimate_topup_for_sunrise(
        soc, load_w, config.battery_capacity_wh, config.battery_bms_cutoff_soc,
        charge_rate_w, hrs + margin_minutes / 60.0,
    ) if margin_minutes > 0 else survival_topup_min_f
    effective_target_soc = max(config.battery_bms_cutoff_soc, config.auto_topup_target_soc)
    if late_safety_window:
        effective_target_soc = max(effective_target_soc, safety_floor_soc)
    morning_target_soc = next_morning_preserve_target_soc(config, hrs)
    if morning_target_soc is not None and morning_target_soc > effective_target_soc:
        logging.info(
            "Next morning is an outage day; sunrise target raised from %g%% to the preserve threshold %g%%",
            effective_target_soc, morning_target_soc,
        )
        effective_target_soc = morning_target_soc
    target_topup_min_f = estimate_topup_for_sunrise(
        soc, load_w, config.battery_capacity_wh, effective_target_soc,
        charge_rate_w, hrs,
    )
    topup_candidates = [
        value for value in (target_topup_min_f, margin_topup_min_f)
        if value is not None
    ]
    # The decision uses the policy target. The headroom sizes the window past it,
    # because a plan that lands exactly on target re-arms the next checks after
    # the same drain that caused the window in the first place.
    headroom_soc = max(0.0, config.auto_topup_headroom_soc)
    plan_target_soc = effective_target_soc + headroom_soc
    topup_min_f = max(topup_candidates) if topup_candidates else None
    if topup_min_f is None or topup_min_f <= 0:
        margin_text = f" plus {margin_minutes:.0f}min margin" if margin_minutes > 0 else ""
        print(f"Battery sufficient to reach sunrise{margin_text} (SOC={soc:.0f}%, {hrs:.1f}h remaining).")
        return 0

    plan_min_f = topup_min_f
    if headroom_soc > 0:
        plan_candidates = [
            value for value in (
                estimate_topup_for_sunrise(
                    soc, load_w, config.battery_capacity_wh, plan_target_soc,
                    charge_rate_w, hrs,
                ),
                estimate_topup_for_sunrise(
                    soc, load_w, config.battery_capacity_wh, plan_target_soc,
                    charge_rate_w, hrs + margin_minutes / 60.0,
                ) if margin_minutes > 0 else None,
            )
            if value is not None
        ]
        if plan_candidates:
            plan_min_f = max(plan_min_f, max(plan_candidates))

    # Floor at 1 min: topup_min_f can be e.g. 0.3 (passes the >0 check above) yet
    # round to 0, which would make command_pause raise on a 0-hour pause.
    topup_min = max(1, round(plan_min_f))
    if (
        config.auto_topup_min_minutes > 0
        and topup_min_f < config.auto_topup_min_minutes
    ):
        calculated_text = f"{topup_min_f:.1f}min"
        msg = (
            f"Calculated topup {calculated_text} is below AUTO_TOPUP_MIN_MINUTES="
            f"{config.auto_topup_min_minutes:g}; skipping Utility switch."
        )
        logging.info(msg)
        print(msg)
        append_mode_audit(
            config,
            "auto-topup-check",
            soc=soc,
            previous_mode=previous_mode,
            action="topup-skipped-short",
            result="ok",
            note=f"calculated {calculated_text} < minimum {config.auto_topup_min_minutes:g}min",
        )
        return 0
    # The Discord cap belongs to a manual /growatt_topup request, which a human
    # is watching. A scheduled top-up is sized by the sunrise horizon maths: the
    # survival requirement is bounded by the hours to sunrise, so clamping it
    # here only made every long plan expire short and start a second window.
    if config.auto_topup_max_minutes > 0:
        topup_min = min(topup_min, max(1, round(config.auto_topup_max_minutes)))

    if config.auto_topup_solar_skip_kwh_m2 > 0 and not late_safety_window:
        from growatt_guard.weather import get_tomorrow_solar_kwh_m2
        tomorrow_kwh = get_tomorrow_solar_kwh_m2(config)
        if tomorrow_kwh is not None and tomorrow_kwh >= config.auto_topup_solar_skip_kwh_m2:
            survival_safe = survival_topup_min_f is not None and survival_topup_min_f <= 0
            margin_safe = margin_topup_min_f is not None and margin_topup_min_f <= 0
            if not (survival_safe and margin_safe):
                logging.info(
                    "Sunny forecast %.1f kWh/m2 ignored: survival_topup=%s, margin_topup=%s.",
                    tomorrow_kwh,
                    "unknown" if survival_topup_min_f is None else f"{survival_topup_min_f:.0f}min",
                    "unknown" if margin_topup_min_f is None else f"{margin_topup_min_f:.0f}min",
                )
                tomorrow_kwh = None
        if tomorrow_kwh is not None and tomorrow_kwh >= config.auto_topup_solar_skip_kwh_m2:
            msg = (
                f"Solar forecast {tomorrow_kwh:.1f} kWh/m² ≥ {config.auto_topup_solar_skip_kwh_m2:g} kWh/m²"
                f" — skipping {topup_min}min topup (sunny tomorrow)."
            )
            logging.info(msg)
            print(msg)
            append_mode_audit(
                config, "auto-topup-check", soc=soc, previous_mode=previous_mode,
                action="topup-skipped-sunny", result="ok",
                note=f"solar {tomorrow_kwh:.1f} kWh/m², threshold {config.auto_topup_solar_skip_kwh_m2:g}",
            )
            if config.discord_notify_success and not config.dry_run:
                notify_key = "sunny-topup-skip"
                if topup_skip_notification_due(notify_key):
                    if send_discord_embed(
                        config,
                        embed_topup_skipped_sunny(
                            soc,
                            topup_min,
                            tomorrow_kwh,
                            config.auto_topup_solar_skip_kwh_m2,
                        ),
                    ):
                        write_topup_skip_notification_state(
                            notify_key,
                            {
                                "soc": soc,
                                "topup_min": topup_min,
                                "forecast_kwh_m2": tomorrow_kwh,
                                "threshold_kwh_m2": config.auto_topup_solar_skip_kwh_m2,
                                "margin_minutes": margin_minutes,
                            },
                        )
            return 0

    reason_prefix = "Late safety topup" if late_safety_window else "Auto-topup"
    reason = f"{reason_prefix}: {topup_min}min needed for {hrs:.1f}h until sunrise"
    if margin_minutes > 0:
        reason += f" (+{margin_minutes:.0f}min margin)"
    if effective_target_soc > config.battery_bms_cutoff_soc:
        reason += f" (target {effective_target_soc:g}% SOC at sunrise)"
    paused_until = utc_now() + dt.timedelta(minutes=topup_min)

    # Completion target is the SOC needed when the planned Utility window ends,
    # not the SOC needed right now. The topup period itself avoids discharge.
    current_soc_target = _topup_completion_target_soc(
        plan_target_soc,
        load_w,
        config.battery_capacity_wh,
        hrs,
        topup_min,
    )
    if margin_minutes > 0:
        margin_target = _topup_completion_target_soc(
            config.battery_bms_cutoff_soc,
            load_w,
            config.battery_capacity_wh,
            hrs + margin_minutes / 60.0,
            topup_min,
        )
        current_soc_target = max(current_soc_target, margin_target)

    current_soc_target = _reachable_target_soc(
        current_soc_target,
        soc,
        charge_rate_w,
        config.battery_capacity_wh,
        topup_min,
    )

    reason += f" (topup target {current_soc_target:.0f}% SOC)"
    _persist_auto_topup_intent(
        config,
        minutes=topup_min,
        reason=reason,
        paused_until=paused_until,
        start_soc=soc,
        start_load_w=load_w,
        target_soc=current_soc_target,
    )

    try:
        result = set_mode(api, config, device, "utility")
    except Exception as exc:  # noqa: BLE001
        append_mode_audit(
            config, "auto-topup-check", soc=soc, previous_mode=previous_mode,
            action="utility-failed", result="error", note=str(exc),
        )
        # The request may have reached the inverter even when the cloud call failed.
        # Keep ownership intent so the completion check can reconcile by returning SBU.
        raise

    audit_note = (
        f"{topup_min}min, {hrs:.1f}h to sunrise, "
        f"planned_min={topup_min}, target_soc={current_soc_target:g}, "
        f"sunrise_target_soc={effective_target_soc:g}, "
        f"planned_load_w={load_w:g}, "
        f"planned_load_source={learned_source}, "
        f"planned_charge_rate_w={charge_rate_w:g}, "
        f"plan_kind={'late-safety' if late_safety_window else 'reserve'}"
    )
    if morning_target_soc is not None:
        audit_note += f", morning_target_soc={morning_target_soc:g}"
    append_mode_audit(
        config, "auto-topup-check", soc=soc, previous_mode=previous_mode,
        action="auto-topup-started", result=result, note=audit_note,
    )
    target_soc_arg = plan_target_soc if plan_target_soc > config.battery_bms_cutoff_soc else None
    if config.discord_notify_success and not config.dry_run:
        send_discord_embed(config, embed_auto_topup_started(
            soc,
            topup_min,
            hrs,
            load_w,
            target_soc=target_soc_arg,
            completion_target_soc=current_soc_target,
        ))

    target_note = f", target {plan_target_soc:g}% SOC" if target_soc_arg else ""
    print(f"Auto-topup started: {topup_min}min on Utility (SOC={soc:.0f}%, {hrs:.1f}h to sunrise{target_note}).")
    return 0


def _topup_record_charge_rate(
    config: Config,
    start_soc: float | None,
    end_soc: float | None,
    actual_min: float,
) -> float | None:
    """Record implied charge rate from a completed topup if there was SOC gain."""
    if end_soc is None or start_soc is None or config.battery_capacity_wh <= 0:
        return None
    soc_gain = end_soc - start_soc
    if soc_gain <= 0:
        return None
    energy_wh = soc_gain / 100.0 * config.battery_capacity_wh
    implied_rate_w = energy_wh / (max(1.0, actual_min) / 60.0)
    append_charge_rate_reading(implied_rate_w)
    return implied_rate_w


def _topup_completion_note(
    *,
    start_soc: float | None,
    end_soc: float | None,
    target_soc: float | None,
    actual_min: float,
    implied_rate_w: float | None,
    ownership: str,
    planned_min: float | None = None,
    planned_load_w: float | None = None,
    planned_charge_rate_w: float | None = None,
    plan_kind: str = "unknown",
) -> str:
    parts = [f"actual_min={actual_min:.0f}", f"ownership={ownership}"]
    if planned_min is not None:
        parts.append(f"planned_min={planned_min:g}")
    if start_soc is not None:
        parts.append(f"start_soc={start_soc:g}")
    if end_soc is not None:
        parts.append(f"end_soc={end_soc:g}")
    if target_soc is not None:
        parts.append(f"target_soc={target_soc:g}")
    if implied_rate_w is not None:
        parts.append(f"implied_rate_w={implied_rate_w:.0f}")
    if planned_load_w is not None:
        parts.append(f"planned_load_w={planned_load_w:g}")
    if planned_charge_rate_w is not None:
        parts.append(f"planned_charge_rate_w={planned_charge_rate_w:g}")
    parts.append(f"plan_kind={plan_kind}")
    return ", ".join(parts)


def _optional_float(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _read_topup_end_soc(config: Config) -> float | None:
    try:
        _, _, status = load_context(config)
        result = extract_completion_soc(status)
        return result[0] if result else None
    except Exception as exc:  # noqa: BLE001 - completion must still restore SBU without telemetry
        logging.warning("topup-complete-check: could not read final SOC: %s", exc)
        return None


def _elapsed_minutes(started_at: object, default: float = 0.0) -> float:
    if not started_at:
        return default
    try:
        return max(1.0, (utc_now() - parse_utc_datetime(str(started_at))).total_seconds() / 60.0)
    except ValueError:
        return default


def _return_sbu_and_clear_topup(config: Config) -> int:
    try:
        result = command_return_sbu(config)
    except Exception:
        logging.warning("topup-complete-check: return-sbu failed; state preserved for retry")
        raise
    if result != 0:
        logging.warning("topup-complete-check: return-sbu was blocked; state preserved for retry")
        return result
    clear_utility_hold_state()
    clear_topup_state()
    return result


def next_scheduled_return_sbu(
    schedule: dict[str, Any],
    overrides: dict[str, Any],
    now: dt.datetime | None = None,
) -> dt.datetime | None:
    """Earliest scheduled `return-sbu` left today, once a preserve has already fired.

    Returns a naive datetime in the schedule timezone, or None when the profile
    is not inside its preserve window. That window is the only period where the
    schedule itself wants Utility while SOC is low; outside it — evenings,
    overnight, and before the first preserve — completion keeps its documented
    "return to SBU" behaviour instead of holding grid power.
    """
    local_now = now if now is not None else dt.datetime.now(schedule_timezone(schedule)).replace(tzinfo=None)
    preserve_fired = False
    returns: list[dt.datetime] = []
    for job in effective_schedule_jobs_on_date(schedule, overrides, local_now.date()):
        if job.status == "skip":
            continue
        command = job.effective_command
        if command == "preserve-battery":
            if any(fire <= local_now for fire in job.fires):
                preserve_fired = True
        elif command == "return-sbu":
            returns.extend(fire for fire in job.fires if fire > local_now)
    if not preserve_fired or not returns:
        return None
    return min(returns)


def _defer_completion_to_scheduled_return(config: Config, soc: float | None) -> dt.datetime | None:
    """Hold Utility for the scheduled return when a top-up ends under threshold.

    A user-initiated top-up still returns to SBU at its deadline, but when the
    profile's preserve window is running and SOC is under the preserve
    threshold, forcing SBU only to wait for a retry fights the schedule. Keep
    the same owned Utility hold alive until the scheduled `return-sbu`, which
    then owns the switch back.
    """
    if soc is None:
        return None
    try:
        threshold_decision = choose_preserve_threshold(config)
    except Exception as exc:  # noqa: BLE001 - completion must still return to SBU
        logging.warning("topup-complete-check: could not resolve preserve threshold: %s", exc)
        return None
    if soc >= threshold_decision.threshold:
        return None
    try:
        schedule = validate_schedule()
        next_return = next_scheduled_return_sbu(schedule, validate_schedule_overrides(schedule))
    except Exception as exc:  # noqa: BLE001 - completion must still return to SBU
        logging.warning("topup-complete-check: could not read the schedule: %s", exc)
        return None
    if next_return is None:
        return None

    schedule_tz = schedule_timezone(schedule)
    expiry = next_return.replace(tzinfo=schedule_tz).astimezone(dt.timezone.utc)
    minutes = max(1, int((expiry - utc_now()).total_seconds() // 60))
    note = (
        f"SOC {soc:g}% below preserve threshold {threshold_decision.threshold:g}% "
        f"({threshold_decision.reason}); Utility held until scheduled return-sbu {next_return:%H:%M}"
    )
    clear_topup_state()
    write_utility_hold_state(
        ownership="owned",
        target_soc=None,
        max_expiry=expiry,
        start_soc=soc,
        completion_policy="time",
        minutes=minutes,
        reason=f"Top-up complete: {note}",
    )
    append_mode_audit(
        config,
        "topup-complete-check",
        soc=soc,
        action="topup-complete-deferred",
        result="ok",
        note=note,
    )
    logging.info("topup-complete-check: %s", note)
    return next_return


def command_topup_complete_check(config: Config) -> int:
    """Complete an active top-up without blocking unrelated scheduled mode jobs.

    This command runs every minute so a time-boxed top-up ends within a minute
    of its deadline; the no-op path reads no Growatt data and takes no
    mode-command lock, so a busy schedule cannot delay a completion by a tick.
    """
    hold_state = read_utility_hold_state()
    topup_state = read_topup_state()
    if hold_state is None and topup_state is None and find_overdue_unclosed_topup() is None:
        print("No active topup.")
        return 0

    return run_with_command_lock(
        config,
        "topup-complete-check",
        lambda: _command_topup_complete_check_locked(config),
    )


def _command_topup_complete_check_locked(config: Config) -> int:
    hold_state = read_utility_hold_state()
    topup_state = read_topup_state()

    # Nothing active — check audit for overdue unclosed topup.
    if hold_state is None and topup_state is None:
        overdue = find_overdue_unclosed_topup()
        if overdue is not None:
            row = overdue["row"]
            message = (
                "No active topup state, but the audit log shows an overdue "
                f"auto-topup from {row.get('timestamp', 'unknown time')} with no later SBU return; repairing."
            )
            logging.warning(message)
            print(message)
            return command_return_sbu(config)
        print("No active topup.")
        return 0

    # ---- SOC-based completion path (owned/adopted utility hold) ----
    if hold_state is not None and hold_state.get("completion_policy", "soc") == "soc":
        ownership = str(hold_state.get("ownership", "owned"))
        target_soc_raw = hold_state.get("target_soc")
        max_expiry_str = hold_state.get("max_expiry")
        start_soc_raw = hold_state.get("start_soc")
        planned_min = _optional_float(hold_state.get("minutes"))
        planned_load_w = _optional_float(hold_state.get("start_load_w"))
        started_at_str = hold_state.get("started_at")
        reason = str(hold_state.get("reason") or "")
        plan_kind = (
            "adopted"
            if ownership == "adopted"
            else "late-safety"
            if reason.startswith("Late safety topup")
            else "reserve"
        )

        target_soc = _optional_float(target_soc_raw)
        start_soc = _optional_float(start_soc_raw)
        end_soc = _read_topup_end_soc(config)
        actual_min = _elapsed_minutes(started_at_str)
        # Read before this top-up's own sample is recorded, so the note shows the
        # rate the planner sized it with. Adopted holds were not sized by the planner.
        planned_charge_rate_w = (
            config.battery_charge_rate_w if ownership == "adopted" else _planning_charge_rate_w(config)[0]
        )

        # Check if SOC target reached (early completion).
        if target_soc is not None and end_soc is not None and end_soc >= target_soc:
            logging.info("Topup SOC target reached: %.0f%% >= %.0f%%", end_soc, target_soc)
            implied_rate_w = _topup_record_charge_rate(config, start_soc, end_soc, actual_min)
            append_mode_audit(
                config,
                "topup-complete-check",
                soc=end_soc,
                action="topup-target-reached",
                result="ok",
                note=_topup_completion_note(
                    start_soc=start_soc,
                    end_soc=end_soc,
                    target_soc=target_soc,
                    actual_min=actual_min,
                    implied_rate_w=implied_rate_w,
                    ownership=ownership,
                    planned_min=planned_min,
                    planned_load_w=planned_load_w,
                    planned_charge_rate_w=planned_charge_rate_w,
                    plan_kind=plan_kind,
                ),
            )
            if config.discord_notify_success and not config.dry_run:
                send_discord_embed(config, embed_topup_soc_complete(
                    start_soc or end_soc, end_soc, target_soc, actual_min, ownership=ownership,
                ))
            print(f"Topup complete: reached {end_soc:.0f}% (target {target_soc:.0f}%), returning to SBU.")
            command_resume(config)
            return _return_sbu_and_clear_topup(config)

        # Check max expiry.
        if max_expiry_str:
            try:
                max_expiry = parse_utc_datetime(str(max_expiry_str))
            except ValueError:
                max_expiry = None

            if max_expiry is not None and utc_now() >= max_expiry:
                # Expiry reached — determine outcome based on final SOC.
                floor_soc = config.auto_topup_sunrise_floor_soc
                # A reading within one point of a fractional target is the target as
                # far as the inverter can report it, so it is a completion, not a miss.
                reached_at_expiry = (
                    _target_reached_within_resolution(end_soc, target_soc)
                    and end_soc is not None
                    and end_soc > floor_soc
                )
                if reached_at_expiry:
                    logging.info(
                        "Topup ended at its time limit within one point of target: end_soc=%s target=%s",
                        end_soc, target_soc,
                    )
                else:
                    logging.warning(
                        "Topup max expiry reached: end_soc=%s target=%s", end_soc, target_soc
                    )
                implied_rate_w = _topup_record_charge_rate(config, start_soc, end_soc, actual_min)
                append_mode_audit(
                    config,
                    "topup-complete-check",
                    soc=end_soc,
                    action="topup-target-reached" if reached_at_expiry else "topup-expired",
                    result="ok",
                    note=_topup_completion_note(
                        start_soc=start_soc,
                        end_soc=end_soc,
                        target_soc=target_soc,
                        actual_min=actual_min,
                        implied_rate_w=implied_rate_w,
                        ownership=ownership,
                        planned_min=planned_min,
                        planned_load_w=planned_load_w,
                        planned_charge_rate_w=planned_charge_rate_w,
                        plan_kind=plan_kind,
                    ),
                )
                command_resume(config)
                if reached_at_expiry and end_soc is not None and target_soc is not None:
                    if config.discord_notify_success and not config.dry_run:
                        send_discord_embed(config, embed_topup_soc_complete(
                            start_soc or end_soc, end_soc, target_soc, actual_min, ownership=ownership,
                        ))
                    print(
                        f"Topup complete: {end_soc:.0f}% is within one point of the "
                        f"{target_soc:.1f}% target; returning to SBU."
                    )
                elif end_soc is not None and end_soc <= floor_soc:
                    # At or below safety floor — urgent alert.
                    if config.discord_notify_failure and not config.dry_run:
                        send_discord_embed(config, embed_topup_failed_low(
                            end_soc, target_soc or 0, ownership=ownership,
                        ))
                    print(
                        f"Topup expired at {end_soc:.0f}% — at or below {floor_soc:.0f}% floor. "
                        "Returning to SBU; investigate manually."
                    )
                else:
                    # Above floor but below target — soft completion.
                    if config.discord_notify_success and not config.dry_run:
                        send_discord_embed(config, embed_topup_below_target(
                            start_soc or (end_soc or 0), end_soc or 0,
                            target_soc or 0, ownership=ownership,
                        ))
                    soc_str = f"{end_soc:.0f}%" if end_soc is not None else "unknown"
                    print(f"Topup expired below target: {soc_str} (target {target_soc:.0f}%); returning to SBU.")
                return _return_sbu_and_clear_topup(config)

            if max_expiry is not None:
                remaining_min = max(0, int((max_expiry - utc_now()).total_seconds() // 60))
                soc_str = f"{end_soc:.0f}%" if end_soc is not None else "unknown"
                target_str = f"{target_soc:.0f}%" if target_soc is not None else "unknown"
                print(f"Topup active ({ownership}): SOC {soc_str} / {target_str} target, ~{remaining_min} min max remaining.")
                return 0

        # Hold exists but no max_expiry and target not reached — still active.
        print("Topup active; skipping.")
        return 0

    # ---- Time-based completion policy (including migrated legacy topup state) ----
    if topup_is_active():
        try:
            paused_until = parse_utc_datetime(str(topup_state["paused_until"]))
            remaining = max(0, int((paused_until - utc_now()).total_seconds() // 60))
            print(f"Topup still active (~{remaining} min remaining); skipping.")
        except (KeyError, ValueError):
            print("Topup still active; skipping.")
        return 0

    logging.info("Topup window expired; completing topup (legacy time-based).")

    end_soc_legacy = _read_topup_end_soc(config)

    command_resume(config)

    start_soc_legacy = _optional_float(topup_state.get("start_soc"))
    planned_min = _optional_float(topup_state.get("minutes")) or 0.0
    actual_min_legacy = _elapsed_minutes(topup_state.get("started_at"), planned_min)

    if end_soc_legacy is not None and start_soc_legacy is not None and config.battery_capacity_wh > 0:
        soc_gain = end_soc_legacy - start_soc_legacy
        if soc_gain > 0:
            energy_wh = soc_gain / 100.0 * config.battery_capacity_wh
            implied_rate_w = energy_wh / (actual_min_legacy / 60.0)

            history = append_charge_rate_reading(implied_rate_w)
            rates = [r["rate_w"] for r in history if isinstance(r.get("rate_w"), (int, float))]
            avg_rate_w = sum(rates) / len(rates) if len(rates) >= 2 else None

            print(
                f"Topup complete: {actual_min_legacy:.0f}min, "
                f"{start_soc_legacy:.0f}% → {end_soc_legacy:.0f}% (+{soc_gain:.0f}%)\n"
                f"Implied charge rate: {implied_rate_w:.0f} W (configured: {config.battery_charge_rate_w:g} W)"
            )
            if avg_rate_w is not None:
                print(f"  Avg charge rate ({len(rates)} readings): {avg_rate_w:.0f} W")
                ref_rate = avg_rate_w
            else:
                ref_rate = implied_rate_w
            if config.battery_charge_rate_w > 0:
                diff_pct = abs(ref_rate - config.battery_charge_rate_w) / config.battery_charge_rate_w * 100
                if diff_pct >= 10:
                    print(f"  Tip: consider updating BATTERY_CHARGE_RATE_W={ref_rate:.0f}")
            if config.discord_notify_success and not config.dry_run:
                send_discord_embed(config, embed_topup_complete_summary(
                    start_soc_legacy, end_soc_legacy, actual_min_legacy,
                    implied_rate_w, config.battery_charge_rate_w,
                    avg_rate_w=avg_rate_w, reading_count=len(rates),
                ))
        else:
            print(f"Topup complete: {start_soc_legacy:.0f}% → {end_soc_legacy:.0f}% (no SOC gain detected).")
    else:
        print("Topup complete.")

    deferred_until = _defer_completion_to_scheduled_return(config, end_soc_legacy)
    if deferred_until is not None:
        print(
            f"Topup complete at {end_soc_legacy:g}%; Utility held until the scheduled "
            f"return-sbu at {deferred_until:%H:%M}."
        )
        return 0

    return _return_sbu_and_clear_topup(config)


def command_adopt_utility(config: Config, target_soc: float) -> int:
    """Adopt the current Utility state and schedule auto-return at target_soc%."""
    if config.battery_capacity_wh <= 0 or config.battery_charge_rate_w <= 0:
        raise GrowattGuardError(
            "BATTERY_CAPACITY_WH and BATTERY_CHARGE_RATE_W must be configured for adopt-utility."
        )

    api, device, status = load_context(config)
    soc_result = extract_completion_soc(status)
    if not soc_result:
        raise GrowattGuardError("Could not read SOC from Growatt.")
    soc, _ = soc_result
    previous_mode = describe_status_output_source(status)
    current_source = extract_spf_output_source(status)

    if not (current_source and current_source[0] == "2"):
        raise GrowattGuardError(
            f"Inverter is not currently on Utility (mode: {previous_mode}). "
            "adopt-utility is only valid when already on Utility."
        )

    existing = utility_hold_ownership()
    if existing in ("owned", "adopted"):
        print(f"Hold already {existing}; current SOC {soc:.0f}%.")
        return 0

    eta_min = _eta_minutes(soc, target_soc, config.battery_capacity_wh, config.battery_charge_rate_w)
    if eta_min is None:
        raise GrowattGuardError("Cannot compute ETA: check BATTERY_CAPACITY_WH and BATTERY_CHARGE_RATE_W.")

    max_min, max_expiry = _topup_max_expiry(eta_min)

    append_mode_audit(
        config, "adopt-utility", soc=soc, previous_mode=previous_mode,
        action="adopted", result="ok",
        note=f"target {target_soc:.0f}%, eta {eta_min:.0f}min",
    )
    if not config.dry_run:
        write_utility_hold_state(ownership="adopted", target_soc=target_soc, max_expiry=max_expiry, start_soc=soc)
        command_pause(config, max_min / 60.0, f"adopted Utility to {target_soc:.0f}%")

    if config.discord_notify_success and not config.dry_run:
        send_discord_embed(config, embed_topup_soc_started(soc, target_soc, eta_min, max_min, ownership="adopted"))

    from growatt_guard.growatt_api import format_duration_minutes
    print(
        f"Adopted Utility: {soc:.0f}% -> {target_soc:.0f}%, "
        f"ETA {format_duration_minutes(eta_min)}, max {format_duration_minutes(max_min)}, "
        "will return to SBU."
    )
    return 0
