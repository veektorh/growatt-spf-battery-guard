from __future__ import annotations

import datetime as dt
import statistics
from typing import Any

from growatt_guard.daily_generation import read_daily_generation
from growatt_guard.state import (
    read_forecast_calibration_history,
    write_forecast_calibration_history,
)

FORECAST_CALIBRATION_RETENTION_DAYS = 45
FORECAST_CALIBRATION_MIN_SAMPLES = 5
# The remaining-PV split needs a late final sample and a snapshot near the
# requested clock time, or a gap in the metric history reads as zero generation.
PV_REMAINING_MIN_DAYS = 3
PV_REMAINING_MAX_DAYS = 14
PV_REMAINING_MIN_DAY_KWH = 5.0
PV_REMAINING_MAX_SAMPLE_GAP_MINUTES = 90
PV_REMAINING_COMPLETE_HOUR = 17
# The factor is a planning input, so it follows the most recent completed rainy
# days instead of the whole retained history: a six-week pooled window lagged the
# dry-season drop (0.83 pooled against 0.70 in the last eleven days) by weeks.
RAINY_FORECAST_RECENT_DAYS = 14
RAINY_FORECAST_DEFAULT_FACTOR = 0.60
RAINY_FORECAST_MIN_FACTOR = 0.40
RAINY_FORECAST_MAX_FACTOR = 1.00
# Sunny days also drift seasonally (e.g. Harmattan haze/dust, winter sun angle),
# so learn a rolling factor over recent uncapped sunny days for the dashboard.
SUNNY_FORECAST_RECENT_DAYS = 14
SUNNY_FORECAST_DEFAULT_FACTOR = 1.00
SUNNY_FORECAST_MIN_FACTOR = 0.50
SUNNY_FORECAST_MAX_FACTOR = 1.15


def _capped_dates_from_ledger() -> set[str]:
    try:
        rows = read_daily_generation()
    except Exception:  # noqa: BLE001 - calibration must stay resilient if ledger is unreadable
        return set()
    return {
        str(row["date"])
        for row in rows
        if row.get("date") and (_number(row.get("capped_min")) or 0.0) > 0.0
    }


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _actual_pv_by_date(
    metrics_history: list[dict[str, Any]],
    today: dt.date,
) -> dict[str, float]:
    actual: dict[str, float] = {}
    for row in metrics_history:
        timestamp = row.get("timestamp")
        value = _number(row.get("pv_today_kwh"))
        if not timestamp or value is None or value < 0:
            continue
        try:
            row_date = dt.datetime.fromisoformat(str(timestamp)).date()
        except ValueError:
            continue
        if row_date >= today:
            continue
        key = row_date.isoformat()
        actual[key] = max(actual.get(key, 0.0), value)
    return actual


def summarize_pv_remaining_fraction(
    metrics_history: list[dict[str, Any]],
    now: dt.datetime | None = None,
    *,
    min_days: int = PV_REMAINING_MIN_DAYS,
    max_days: int = PV_REMAINING_MAX_DAYS,
) -> dict[str, Any] | None:
    """Median share of a completed day's PV still to come at this clock time.

    The irradiance forecast converts the remainder of the day at the same
    average ratio as the morning, but this array's output collapses after about
    14:00, so that share overstates the afternoon. The observed share of recent
    completed days gives the missing shape without touching full-day totals.

    Returns None until `min_days` completed days carry a late final sample and a
    snapshot within the gap allowance of the requested time.
    """
    local_now = now or dt.datetime.now().astimezone()
    if local_now.tzinfo is not None:
        # History rows and `now` are written from the same host clock, so their
        # wall-clock time is the shared basis; the offset just labels it.
        local_now = local_now.replace(tzinfo=None)
    today = local_now.date()

    samples_by_day: dict[dt.date, list[tuple[dt.datetime, float]]] = {}
    for row in metrics_history:
        timestamp = row.get("timestamp")
        value = _number(row.get("pv_today_kwh"))
        if not timestamp or value is None or value < 0:
            continue
        try:
            parsed = dt.datetime.fromisoformat(str(timestamp))
        except ValueError:
            continue
        if parsed.tzinfo is not None:
            parsed = parsed.replace(tzinfo=None)
        if parsed.date() >= today:
            continue
        samples_by_day.setdefault(parsed.date(), []).append((parsed, value))

    fractions: list[float] = []
    for day in sorted(samples_by_day)[-max_days:]:
        samples = sorted(samples_by_day[day])
        total = samples[-1][1]
        if total < PV_REMAINING_MIN_DAY_KWH:
            continue
        if samples[-1][0].hour < PV_REMAINING_COMPLETE_HOUR:
            continue
        cutoff = dt.datetime.combine(day, local_now.time())
        before = [ts for ts, _ in samples if ts <= cutoff]
        if not before:
            continue
        if (cutoff - before[-1]).total_seconds() > PV_REMAINING_MAX_SAMPLE_GAP_MINUTES * 60:
            continue
        generated_before = next(value for ts, value in reversed(samples) if ts <= cutoff)
        fractions.append(min(1.0, max(0.0, (total - generated_before) / total)))

    if len(fractions) < min_days:
        return None
    return {
        "remaining_fraction": round(statistics.median(fractions), 3),
        "sample_days": len(fractions),
        "source": "observed daily shape",
    }


def _summarize(
    rows: list[dict[str, Any]],
    sunny_threshold_kwh_m2: float,
    *,
    capped_dates: set[str] | None = None,
) -> dict[str, Any]:
    completed = [
        row for row in rows
        if _number(row.get("predicted_kwh")) is not None and _number(row.get("actual_kwh")) is not None
    ]
    errors = [float(row["actual_kwh"]) - float(row["predicted_kwh"]) for row in completed]
    percentage_errors = [
        abs(float(row["actual_kwh"]) - float(row["predicted_kwh"])) / float(row["actual_kwh"]) * 100
        for row in completed
        if float(row["actual_kwh"]) >= 0.5
    ]
    predicted_total = sum(float(row["predicted_kwh"]) for row in completed)
    actual_total = sum(float(row["actual_kwh"]) for row in completed)
    realization_ratio = actual_total / predicted_total if predicted_total > 0 else None
    sample_count = len(completed)

    rainy_rows = [
        row for row in completed
        if str(row.get("weather_category", "")).strip().lower() == "rainy/cloudy"
    ]
    rainy_predicted = sum(float(row["predicted_kwh"]) for row in rainy_rows)
    rainy_actual = sum(float(row["actual_kwh"]) for row in rainy_rows)
    rainy_ratio = rainy_actual / rainy_predicted if rainy_predicted > 0 else None
    recent_rainy_rows = rainy_rows[-RAINY_FORECAST_RECENT_DAYS:]
    recent_predicted = sum(float(row["predicted_kwh"]) for row in recent_rainy_rows)
    recent_actual = sum(float(row["actual_kwh"]) for row in recent_rainy_rows)
    recent_rainy_ratio = recent_actual / recent_predicted if recent_predicted > 0 else None
    rainy_sample_count = len(recent_rainy_rows)
    rainy_errors = [
        float(row["actual_kwh"]) - float(row["predicted_kwh"])
        for row in recent_rainy_rows
    ]
    confidence = (
        "high" if rainy_sample_count >= RAINY_FORECAST_RECENT_DAYS
        else ("medium" if rainy_sample_count >= FORECAST_CALIBRATION_MIN_SAMPLES else "learning")
    )
    rainy_factor = RAINY_FORECAST_DEFAULT_FACTOR
    rainy_factor_source = "conservative default"
    if rainy_sample_count >= FORECAST_CALIBRATION_MIN_SAMPLES and recent_rainy_ratio is not None:
        rainy_factor = round(
            min(RAINY_FORECAST_MAX_FACTOR, max(RAINY_FORECAST_MIN_FACTOR, recent_rainy_ratio)),
            2,
        )
        rainy_factor_source = "learned from recent rainy/cloudy days"
        recommendation = (
            f"Rainy/cloudy forecasts use {rainy_factor * 100:.0f}% of the Open-Meteo base, "
            f"learned from the last {rainy_sample_count} comparable completed day(s)."
        )
    else:
        remaining = FORECAST_CALIBRATION_MIN_SAMPLES - rainy_sample_count
        recommendation = (
            f"Using a conservative {RAINY_FORECAST_DEFAULT_FACTOR * 100:.0f}% rainy/cloudy factor; "
            f"collect {remaining} more comparable completed day(s) before learning it."
        )

    sunny_rows = [
        row for row in completed
        if str(row.get("weather_category", "")).strip().lower() == "sunny"
        or (
            sunny_threshold_kwh_m2 > 0
            and (_number(row.get("irradiance_kwh_m2")) or 0) >= sunny_threshold_kwh_m2
            and str(row.get("weather_category", "")).strip().lower() != "rainy/cloudy"
        )
    ]
    sunny_predicted = sum(float(row["predicted_kwh"]) for row in sunny_rows)
    sunny_actual = sum(float(row["actual_kwh"]) for row in sunny_rows)
    capped_set = _capped_dates_from_ledger() if capped_dates is None else capped_dates
    uncapped_sunny_rows = [
        row for row in sunny_rows
        if str(row.get("forecast_date", "")) not in capped_set
    ]
    recent_sunny_rows = uncapped_sunny_rows[-SUNNY_FORECAST_RECENT_DAYS:]
    recent_sunny_predicted = sum(float(row["predicted_kwh"]) for row in recent_sunny_rows)
    recent_sunny_actual = sum(float(row["actual_kwh"]) for row in recent_sunny_rows)
    recent_sunny_ratio = (
        recent_sunny_actual / recent_sunny_predicted if recent_sunny_predicted > 0 else None
    )
    sunny_recent_sample_count = len(recent_sunny_rows)
    sunny_errors = [
        float(row["actual_kwh"]) - float(row["predicted_kwh"])
        for row in recent_sunny_rows
    ]
    sunny_factor = SUNNY_FORECAST_DEFAULT_FACTOR
    sunny_factor_source = "unadjusted default"
    if sunny_recent_sample_count >= FORECAST_CALIBRATION_MIN_SAMPLES and recent_sunny_ratio is not None:
        sunny_factor = round(
            min(SUNNY_FORECAST_MAX_FACTOR, max(SUNNY_FORECAST_MIN_FACTOR, recent_sunny_ratio)),
            2,
        )
        sunny_factor_source = "learned from recent sunny days"
        recommendation = (
            f"{recommendation} Sunny forecasts use {sunny_factor * 100:.0f}% of the Open-Meteo base, "
            f"learned from the last {sunny_recent_sample_count} uncapped day(s)."
        )

    return {
        "sample_count": sample_count,
        "confidence": confidence,
        "mean_absolute_error_kwh": round(sum(abs(error) for error in errors) / sample_count, 2) if errors else None,
        "mean_absolute_percentage_error": round(sum(percentage_errors) / len(percentage_errors), 1) if percentage_errors else None,
        "mean_bias_kwh": round(sum(errors) / sample_count, 2) if errors else None,
        "actual_to_forecast_ratio": round(realization_ratio, 3) if realization_ratio is not None else None,
        "recommendation": recommendation,
        "rainy_sample_count": rainy_sample_count,
        "rainy_actual_to_forecast_ratio": round(rainy_ratio, 3) if rainy_ratio is not None else None,
        "rainy_recent_actual_to_forecast_ratio": (
            round(recent_rainy_ratio, 3) if recent_rainy_ratio is not None else None
        ),
        "rainy_adjustment_factor": rainy_factor,
        "rainy_mean_absolute_error_kwh": (
            round(sum(abs(error) for error in rainy_errors) / rainy_sample_count, 2) if rainy_errors else None
        ),
        "rainy_adjustment_source": rainy_factor_source,
        "sunny_sample_count": len(sunny_rows),
        "sunny_recent_sample_count": sunny_recent_sample_count,
        "sunny_actual_to_forecast_ratio": round(sunny_actual / sunny_predicted, 3) if sunny_predicted > 0 else None,
        "sunny_recent_actual_to_forecast_ratio": (
            round(recent_sunny_ratio, 3) if recent_sunny_ratio is not None else None
        ),
        "sunny_adjustment_factor": sunny_factor,
        "sunny_mean_absolute_error_kwh": (
            round(sum(abs(error) for error in sunny_errors) / sunny_recent_sample_count, 2)
            if sunny_errors
            else None
        ),
        "sunny_adjustment_source": sunny_factor_source,
        "recent": completed[-7:],
    }


def summarize_forecast_calibration(
    *,
    current_performance_ratio: float | None = None,
    sunny_threshold_kwh_m2: float = 0.0,
    capped_dates: set[str] | None = None,
) -> dict[str, Any]:
    # Retained for caller compatibility; weather calibration must not tune it.
    del current_performance_ratio
    return _summarize(
        read_forecast_calibration_history(),
        sunny_threshold_kwh_m2,
        capped_dates=capped_dates,
    )


def update_forecast_calibration(
    pv_forecast: dict[str, Any] | None,
    metrics_history: list[dict[str, Any]],
    *,
    current_performance_ratio: float | None = None,
    sunny_threshold_kwh_m2: float = 0.0,
    now: dt.datetime | None = None,
    capped_dates: set[str] | None = None,
) -> dict[str, Any]:
    # Retained for caller compatibility; weather calibration must not tune it.
    del current_performance_ratio
    local_now = now or dt.datetime.now().astimezone()
    today = local_now.date()
    cutoff = today - dt.timedelta(days=FORECAST_CALIBRATION_RETENTION_DAYS)
    rows = []
    for row in read_forecast_calibration_history():
        try:
            forecast_date = dt.date.fromisoformat(str(row.get("forecast_date")))
        except ValueError:
            continue
        if forecast_date >= cutoff:
            rows.append(dict(row))

    actual_by_date = _actual_pv_by_date(metrics_history, today)
    for row in rows:
        actual = actual_by_date.get(str(row.get("forecast_date")))
        if actual is not None:
            row["actual_kwh"] = round(actual, 2)

    predicted = None
    if pv_forecast:
        predicted = _number(pv_forecast.get("base_tomorrow_kwh"))
        if predicted is None:
            predicted = _number(pv_forecast.get("tomorrow_kwh"))
    if predicted is not None:
        target_date = (today + dt.timedelta(days=1)).isoformat()
        rows = [row for row in rows if row.get("forecast_date") != target_date]
        forecast_row: dict[str, Any] = {
            "forecast_date": target_date,
            "issued_at": local_now.isoformat(timespec="seconds"),
            "predicted_kwh": round(predicted, 2),
        }
        irradiance = _number(pv_forecast.get("tomorrow_irradiance_kwh_m2"))
        if irradiance is not None:
            forecast_row["irradiance_kwh_m2"] = round(irradiance, 2)
        weather_category = str(pv_forecast.get("tomorrow_weather_category") or "").strip()
        if weather_category:
            forecast_row["weather_category"] = weather_category
        cloud_cover = _number(pv_forecast.get("tomorrow_cloud_cover"))
        if cloud_cover is not None:
            forecast_row["cloud_cover"] = round(cloud_cover, 1)
        precipitation = _number(pv_forecast.get("tomorrow_precipitation_mm"))
        if precipitation is not None:
            forecast_row["precipitation_mm"] = round(precipitation, 1)
        rows.append(forecast_row)

    rows.sort(key=lambda row: str(row.get("forecast_date", "")))
    write_forecast_calibration_history(rows)
    return _summarize(rows, sunny_threshold_kwh_m2, capped_dates=capped_dates)


def _resolve_weather_factor(
    category: str,
    calibration: dict[str, Any],
) -> tuple[float, str] | None:
    if category == "rainy/cloudy":
        factor = _number(calibration.get("rainy_adjustment_factor"))
        if factor is None:
            factor = RAINY_FORECAST_DEFAULT_FACTOR
        factor = min(RAINY_FORECAST_MAX_FACTOR, max(RAINY_FORECAST_MIN_FACTOR, factor))
        source = str(calibration.get("rainy_adjustment_source") or "conservative default")
        return factor, source

    if category in {"sunny", "normal"}:
        sunny_source = str(calibration.get("sunny_adjustment_source") or "").strip()
        factor = _number(calibration.get("sunny_adjustment_factor"))
        if factor is not None and sunny_source == "learned from recent sunny days":
            factor = min(SUNNY_FORECAST_MAX_FACTOR, max(SUNNY_FORECAST_MIN_FACTOR, factor))
            return factor, sunny_source

    return None


def apply_weather_adjustment(
    pv_forecast: dict[str, Any] | None,
    calibration: dict[str, Any],
) -> dict[str, Any] | None:
    """Apply a non-compounding weather calibration factor to today and tomorrow PV forecasts."""
    if pv_forecast is None:
        return None

    base_kwh = _number(pv_forecast.get("base_tomorrow_kwh"))
    if base_kwh is None:
        base_kwh = _number(pv_forecast.get("tomorrow_kwh"))
    if base_kwh is not None:
        pv_forecast["base_tomorrow_kwh"] = round(base_kwh, 1)
        category = str(pv_forecast.get("tomorrow_weather_category") or "").strip().lower()
        resolved = _resolve_weather_factor(category, calibration)
        if resolved is not None:
            factor, source = resolved
            pv_forecast["tomorrow_kwh"] = round(base_kwh * factor, 1)
            pv_forecast["weather_adjusted"] = True
            pv_forecast["weather_adjustment_factor"] = round(factor, 2)
            pv_forecast["weather_adjustment_source"] = source
        else:
            pv_forecast["weather_adjusted"] = False

    base_today_kwh = _number(pv_forecast.get("base_today_kwh"))
    if base_today_kwh is None:
        base_today_kwh = _number(pv_forecast.get("today_kwh"))
    base_today_remaining_kwh = _number(pv_forecast.get("base_today_remaining_kwh"))
    if base_today_remaining_kwh is None:
        base_today_remaining_kwh = _number(pv_forecast.get("today_remaining_kwh"))

    if base_today_kwh is not None or base_today_remaining_kwh is not None:
        if base_today_kwh is not None:
            pv_forecast["base_today_kwh"] = round(base_today_kwh, 1)
        if base_today_remaining_kwh is not None:
            pv_forecast["base_today_remaining_kwh"] = round(base_today_remaining_kwh, 1)
        today_category = str(pv_forecast.get("today_weather_category") or "").strip().lower()
        today_resolved = _resolve_weather_factor(today_category, calibration)
        if today_resolved is not None:
            factor, source = today_resolved
            if base_today_kwh is not None:
                pv_forecast["today_kwh"] = round(base_today_kwh * factor, 1)
            if base_today_remaining_kwh is not None:
                pv_forecast["today_remaining_kwh"] = round(base_today_remaining_kwh * factor, 1)
            pv_forecast["today_weather_adjusted"] = True
            pv_forecast["today_weather_adjustment_factor"] = round(factor, 2)
            pv_forecast["today_weather_adjustment_source"] = source
        else:
            pv_forecast["today_weather_adjusted"] = False

    return pv_forecast
