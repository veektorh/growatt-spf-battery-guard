from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


SOC_KEYS = (
    "SOC",
    "soc",
    "bmsSoc",
    "capacity",
    "batteryCapacity",
    "batterySoc",
    "batCapacity",
    "batteryPercent",
    "battery_percentage",
    "eCapacity",
)

SPF_OUTPUT_SOURCE = {
    "0": "SBU priority",
    "1": "Solar first",
    "2": "Utility first",
    "3": "SUB priority",
}

PV_POWER_CHANNELS = (
    ("pPv1", "ppv1", "pv1Power", "ppv", "ppvText"),
    ("pPv2", "ppv2", "pv2Power"),
)
PV_TODAY_CHANNELS = (
    ("epv1Today", "ePv1Today"),
    ("epv2Today", "ePv2Today"),
)
# `bmsBatteryTemp` is the only battery temperature this SPF firmware populates;
# `batTemp`, `maxCellTemp`/`minCellTemp` and `bmsTemperature` report 0 when
# unreported and the module probes report -40 as a sentinel. Zero and
# out-of-range readings are therefore skipped, never shown as a real value.
BATTERY_TEMP_KEYS = ("bmsBatteryTemp", "batTemp", "batteryTemp", "maxCellTemp", "cellTemp")
BATTERY_TEMP_MIN_C = -20.0
BATTERY_TEMP_MAX_C = 100.0

DETAIL_PREFERRED_METRIC_KEYS = {
    "pCharge",
    "pCharge1",
    "pChargeText",
    "chargePower",
    "pDischarge",
    "pDischarge1",
    "pDischargeText",
    "dischargePower",
}


def deep_values(data: Any, path: str = "") -> list[tuple[str, Any]]:
    values: list[tuple[str, Any]] = []
    if isinstance(data, dict):
        for key, value in data.items():
            next_path = f"{path}.{key}" if path else str(key)
            values.extend(deep_values(value, next_path))
    elif isinstance(data, list):
        for index, value in enumerate(data):
            values.extend(deep_values(value, f"{path}[{index}]"))
    else:
        values.append((path, data))
    return values


def parse_number(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        match = re.search(r"-?\d+(?:\.\d+)?", value.replace(",", ""))
        if match:
            return float(match.group(0))
    return None


def extract_channel_metric_sum(
    data: Any,
    channels: tuple[tuple[str, ...], ...],
) -> tuple[float, str] | None:
    """Return a summed metric from one alias per physical channel.

    Growatt sometimes reports PV1 as a total-looking key (`ppv`) and PV2 as
    `ppv2`/`pPv2`. Keep this logic shared so dashboard and PVOutput interpret
    those shapes the same way.
    """
    partial: tuple[float, str, int] | None = None

    def remember_partial(total: float, source: str, count: int) -> None:
        nonlocal partial
        if partial is None or count > partial[2] or (count == partial[2] and total > partial[0]):
            partial = (total, source, count)

    def walk(node: Any, path: str = "") -> tuple[float, str] | None:
        if isinstance(node, dict):
            total = 0.0
            paths: list[str] = []
            for aliases in channels:
                for key in aliases:
                    if key not in node:
                        continue
                    parsed = parse_number(node[key])
                    if parsed is None:
                        continue
                    total += parsed
                    paths.append(f"{path}.{key}" if path else key)
                    break
            if paths:
                source = "channel-sum:" + ",".join(paths)
                if len(paths) == len(channels):
                    return total, source
                remember_partial(total, source, len(paths))
            for key, value in node.items():
                result = walk(value, f"{path}.{key}" if path else str(key))
                if result is not None:
                    return result
        elif isinstance(node, list):
            for index, value in enumerate(node):
                result = walk(value, f"{path}[{index}]")
                if result is not None:
                    return result
        return None

    result = walk(data)
    if result is not None:
        return result
    if partial is not None:
        return partial[0], partial[1]
    return None


# Prefer ShinePhone/device SOC for display; keep BMS as a cross-check.
# After connectivity gaps these can diverge (seen: device.capacity=99 vs bmsSoc=79).
SOC_DIVERGENCE_THRESHOLD_PCT = 5.0

# Paths Growatt's app surfaces as the plant/device SOC percentage.
_APP_SOC_PATH_SUFFIXES = (
    "device.capacity",
    "device.soc",
    "device.batterySoc",
)
_BMS_SOC_KEYS = frozenset({"bmsSoc", "bms_soc", "moduleSoc"})
_DETAIL_CAPACITY_KEYS = frozenset({"capacity", "capacityText", "batteryCapacity", "batterySoc", "batCapacity"})


@dataclass(frozen=True)
class SocResolution:
    """Resolved SOC readings for display, protection, and completion decisions."""

    display: float | None
    display_path: str
    protective: float | None
    protective_path: str
    completion: float | None
    completion_path: str
    app: float | None
    app_path: str
    bms: float | None
    bms_path: str
    diverged: bool
    delta: float | None

    def as_tuple(self) -> tuple[float, str] | None:
        if self.display is None:
            return None
        return self.display, self.display_path


def _soc_path_key(path: str) -> str:
    return path.split(".")[-1]


def _is_app_soc_path(path: str) -> bool:
    lowered = path.lower()
    if lowered in {suffix.lower() for suffix in _APP_SOC_PATH_SUFFIXES}:
        return True
    # Plant/device list SOC (ShinePhone), not storageDetailBean.capacity.
    parts = path.split(".")
    if len(parts) >= 2 and parts[0] == "device" and parts[-1] in {"capacity", "soc", "batterySoc", "batteryPercent"}:
        return True
    return False


def _is_bms_soc_path(path: str) -> bool:
    key = _soc_path_key(path)
    if key in _BMS_SOC_KEYS:
        return True
    if key in _DETAIL_CAPACITY_KEYS and "DetailBean" in path:
        return True
    if key in _DETAIL_CAPACITY_KEYS and "storage_params" in path and "device." not in path:
        # Detail/params capacity tracks BMS on SPF payloads.
        return "Bean" in path or "storageDetail" in path or "storage_detail" in path
    return False


def _iter_soc_candidates(data: dict[str, Any]) -> list[tuple[float, str]]:
    flat = deep_values(data)
    found: list[tuple[float, str]] = []
    seen_paths: set[str] = set()
    for wanted_key in SOC_KEYS:
        for path, value in flat:
            if path in seen_paths:
                continue
            if _soc_path_key(path) != wanted_key:
                continue
            parsed = parse_number(value)
            if parsed is None or not (0 <= parsed <= 100):
                continue
            found.append((parsed, path))
            seen_paths.add(path)
    for path, value in flat:
        if path in seen_paths:
            continue
        if "soc" not in path.lower() and "capacity" not in path.lower():
            continue
        parsed = parse_number(value)
        if parsed is None or not (0 < parsed <= 100):
            continue
        found.append((parsed, path))
        seen_paths.add(path)
    return found


def resolve_soc(
    data: dict[str, Any],
    *,
    divergence_threshold_pct: float = SOC_DIVERGENCE_THRESHOLD_PCT,
) -> SocResolution:
    """Resolve app-aligned and BMS SOC with protective/completion policies."""
    candidates = _iter_soc_candidates(data)
    app: tuple[float, str] | None = None
    bms: tuple[float, str] | None = None
    other: tuple[float, str] | None = None
    for value, path in candidates:
        if _is_app_soc_path(path):
            if app is None:
                app = (value, path)
            continue
        if _is_bms_soc_path(path):
            if bms is None:
                bms = (value, path)
            continue
        if other is None:
            other = (value, path)

    # Fall back: first capacity-like candidate if classified sources missing.
    if app is None and bms is None and other is None and candidates:
        other = candidates[0]

    display = app or bms or other
    protective_candidates = [item for item in (app, bms) if item is not None]
    if not protective_candidates and other is not None:
        protective_candidates = [other]
    protective = min(protective_candidates, key=lambda item: item[0]) if protective_candidates else None

    # Completion/full-enough: prefer ShinePhone/app SOC so a stuck-low BMS cannot
    # block top-up completion or SBU return after telemetry desync.
    completion = app or bms or other

    diverged = False
    delta: float | None = None
    if app is not None and bms is not None:
        delta = abs(app[0] - bms[0])
        diverged = delta >= float(divergence_threshold_pct)

    return SocResolution(
        display=display[0] if display else None,
        display_path=display[1] if display else "",
        protective=protective[0] if protective else None,
        protective_path=protective[1] if protective else "",
        completion=completion[0] if completion else None,
        completion_path=completion[1] if completion else "",
        app=app[0] if app else None,
        app_path=app[1] if app else "",
        bms=bms[0] if bms else None,
        bms_path=bms[1] if bms else "",
        diverged=diverged,
        delta=delta,
    )


def extract_soc(data: dict[str, Any]) -> tuple[float, str] | None:
    """Return ShinePhone-aligned SOC for display/status (device.capacity when present)."""
    return resolve_soc(data).as_tuple()


def extract_protective_soc(data: dict[str, Any]) -> tuple[float, str] | None:
    """Return the lower of app/BMS SOC for preserve-battery and emergency alerts."""
    resolved = resolve_soc(data)
    if resolved.protective is None:
        return None
    return resolved.protective, resolved.protective_path


def extract_completion_soc(data: dict[str, Any]) -> tuple[float, str] | None:
    """Return app-aligned SOC for top-up completion and SBU-return gates."""
    resolved = resolve_soc(data)
    if resolved.completion is None:
        return None
    return resolved.completion, resolved.completion_path


def extract_spf_output_source(data: dict[str, Any]) -> tuple[str, str, str] | None:
    # Prefer paths through a *Bean object — avoids shadowing from top-level or device keys
    fallback = None
    for path, value in deep_values(data):
        if path.split(".")[-1] == "outputConfig":
            raw = str(value)
            if "Bean" in path:
                return raw, SPF_OUTPUT_SOURCE.get(raw, f"Unknown ({raw})"), path
            if fallback is None:
                fallback = (raw, SPF_OUTPUT_SOURCE.get(raw, f"Unknown ({raw})"), path)
    return fallback


def output_source_label(raw: str) -> str:
    return SPF_OUTPUT_SOURCE.get(raw, f"Unknown ({raw})")


def extract_first_metric(data: dict[str, Any], keys: tuple[str, ...]) -> tuple[Any, str] | None:
    flat = deep_values(data)
    for wanted_key in keys:
        matches = [
            (path, value)
            for path, value in flat
            if path.split(".")[-1] == wanted_key and value not in (None, "")
        ]
        if not matches:
            continue
        if wanted_key in DETAIL_PREFERRED_METRIC_KEYS:
            matches.sort(key=lambda item: 0 if "Detail" in item[0] else 1)
        path, value = matches[0]
        return value, path
    return None


def extract_max_metric(data: dict[str, Any], keys: tuple[str, ...]) -> float | None:
    """Return the largest numeric value across every matching key.

    Growatt repeats several daily counters in more than one bean, and the
    duplicates are often zero, so the maximum is the only reliable reading.
    """
    values: list[float] = []
    wanted = set(keys)
    for path, value in deep_values(data):
        if path.split(".")[-1] not in wanted:
            continue
        parsed = parse_number(value)
        if parsed is not None:
            values.append(parsed)
    return max(values) if values else None


def format_metric(data: dict[str, Any], label: str, keys: tuple[str, ...], unit: str = "") -> str | None:
    result = extract_first_metric(data, keys)
    if not result:
        return None
    value, _ = result
    if isinstance(value, str) and re.search(r"[a-zA-Z%]", value):
        return f"{label}: {value}"
    return f"{label}: {value}{unit}"


def estimate_runtime(
    soc: float,
    p_discharge_w: float,
    battery_capacity_wh: float,
    bms_cutoff_soc: float = 25.0,
) -> float | None:
    """Return estimated runtime in minutes down to BMS cutoff, or None if inputs are invalid."""
    if battery_capacity_wh <= 0 or p_discharge_w <= 0:
        return None
    if soc <= bms_cutoff_soc:
        return 0.0
    usable_wh = battery_capacity_wh * (soc - bms_cutoff_soc) / 100.0
    return usable_wh / p_discharge_w * 60.0


def estimate_charge_time(
    soc: float,
    p_charge_w: float,
    battery_capacity_wh: float,
) -> float | None:
    """Return estimated time to full charge in minutes, or None if inputs are invalid."""
    if battery_capacity_wh <= 0 or p_charge_w <= 0 or soc >= 100.0:
        return None
    remaining_wh = battery_capacity_wh * (100.0 - soc) / 100.0
    return remaining_wh / p_charge_w * 60.0


def estimate_topup_for_sunrise(
    soc: float,
    load_w: float,
    battery_capacity_wh: float,
    bms_cutoff_soc: float,
    charge_rate_w: float,
    hours_to_sunrise: float,
) -> float | None:
    """Return topup minutes needed to survive until sunrise at current load rate.

    Returns 0.0 if battery is already sufficient, None if inputs are insufficient.
    During topup each minute saves load_w Wh of discharge AND adds charge_rate_w Wh,
    so the effective rate is (charge_rate_w + load_w) Wh per 60 minutes.
    """
    if battery_capacity_wh <= 0 or charge_rate_w <= 0 or hours_to_sunrise <= 0 or load_w <= 0:
        return None
    usable_wh = max(0.0, (soc - bms_cutoff_soc) / 100.0 * battery_capacity_wh)
    needed_wh = load_w * hours_to_sunrise
    if usable_wh >= needed_wh:
        return 0.0
    return (needed_wh - usable_wh) / (charge_rate_w + load_w) * 60.0


def format_duration_minutes(minutes: float) -> str:
    m = round(minutes)
    if m >= 60:
        return f"{m // 60}h {m % 60:02d}m"
    return f"{m}min"


def extract_battery_status(data: dict[str, Any]) -> str | None:
    # DetailBean contains human-readable values like "Discharge", "Charging", "Standby"
    for path, value in deep_values(data):
        if path.split(".")[-1] == "statusText" and "Detail" in path:
            s = str(value).strip()
            if s and "." not in s:
                return s
    # Fallback: any statusText that isn't a dot-notation key like "storage.status.discharge"
    for path, value in deep_values(data):
        if path.split(".")[-1] == "statusText":
            s = str(value).strip()
            if s and "." not in s:
                return s
    return None


def extract_battery_temperature(data: dict[str, Any]) -> tuple[float, str] | None:
    """Return the first plausible battery temperature in °C with its source path."""
    for key in BATTERY_TEMP_KEYS:
        result = extract_first_metric(data, (key,))
        if result is None:
            continue
        celsius = parse_number(result[0])
        if celsius is None or celsius == 0:
            continue
        if not BATTERY_TEMP_MIN_C < celsius <= BATTERY_TEMP_MAX_C:
            continue
        return celsius, result[1]
    return None


def format_battery_temperature(data: dict[str, Any]) -> str:
    """Return a display string such as "30.8 °C", or an em dash when unreported."""
    result = extract_battery_temperature(data)
    if result is None:
        return "—"
    return f"{round(result[0], 1):g} °C"


def _first_metric_number(data: dict[str, Any], keys: tuple[str, ...]) -> tuple[float | None, str]:
    result = extract_first_metric(data, keys)
    if not result:
        return None, ""
    parsed = parse_number(result[0])
    return parsed, result[1]


def detect_grid_bypass(data: dict[str, Any], min_power_w: float = 100.0) -> dict[str, Any]:
    """Detect actual grid bypass/AC charging from live status metrics.

    outputConfig is only the configured priority. SPF payloads can still report
    the real power path through statusText and charge/grid power readings.
    """
    battery_status = extract_battery_status(data) or ""
    output_source = extract_spf_output_source(data)
    charge_w, charge_source = _first_metric_number(data, ("pCharge", "pCharge1", "pChargeText", "chargePower"))
    discharge_w, discharge_source = _first_metric_number(data, ("pDischarge", "pDischarge1", "pDischargeText", "dischargePower"))
    grid_w, grid_source = _first_metric_number(
        data,
        ("pGrid", "pGridText", "gridPower", "pImport", "pImportText", "pAcInput", "pAcInPut", "pacToUser", "pToUser"),
    )
    text_bypass = "bypass" in battery_status.lower()
    grid_charging = (charge_w or 0.0) > min_power_w and (grid_w or 0.0) > min_power_w
    detected = text_bypass or grid_charging
    reasons: list[str] = []
    if text_bypass:
        reasons.append(f"statusText={battery_status}")
    if grid_charging:
        reasons.append(f"grid_w={grid_w:g}, charge_w={charge_w:g}")
    return {
        "detected": detected,
        "reason": "; ".join(reasons),
        "battery_status": battery_status,
        "output_raw": output_source[0] if output_source else "",
        "output_label": output_source[1] if output_source else "",
        "charge_w": charge_w,
        "charge_source": charge_source,
        "discharge_w": discharge_w,
        "discharge_source": discharge_source,
        "grid_w": grid_w,
        "grid_source": grid_source,
    }


POST_SBU_BYPASS_GRACE_SECONDS = 360


def detect_unexpected_grid_bypass(
    data: dict[str, Any],
    min_power_w: float = 100.0,
    recovery_soc: float = 40.0,
    *,
    recent_sbu_return: bool = False,
) -> dict[str, Any]:
    """Detect grid bypass that conflicts with SBU priority.

    Growatt reports normal Utility operation as "Bypass" because the grid is
    feeding the load. For alerts/dashboard warnings, only treat it as bypass
    when the configured output source is SBU and the live power path still
    shows grid bypass or grid charging above the low-SOC recovery band.
    When ``recent_sbu_return`` is true (within the post-SBU telemetry lag
    window), stale bypass telemetry is treated as settling rather than an
    unexpected bypass.
    """
    result = detect_grid_bypass(data, min_power_w=min_power_w)
    output_label = str(result.get("output_label") or "").lower()
    output_raw = str(result.get("output_raw") or "")
    sbu_configured = "sbu" in output_label or output_raw == "0"
    soc_result = extract_protective_soc(data)
    soc = soc_result[0] if soc_result else None
    low_soc_recovery = isinstance(soc, (int, float)) and recovery_soc > 0 and soc <= recovery_soc
    raw_detected = bool(result.get("detected"))
    settling_after_sbu = raw_detected and sbu_configured and not low_soc_recovery and recent_sbu_return
    result["detected"] = raw_detected and sbu_configured and not low_soc_recovery and not recent_sbu_return
    result["expected_utility"] = raw_detected and not sbu_configured
    result["expected_recovery"] = raw_detected and sbu_configured and low_soc_recovery
    result["settling_after_sbu"] = settling_after_sbu
    result["soc"] = soc
    result["recovery_soc"] = recovery_soc
    if (result["expected_utility"] or result["expected_recovery"] or settling_after_sbu) and not result["detected"]:
        result["reason"] = ""
    return result




def extract_device_lost(data: dict[str, Any]) -> bool:
    # Growatt keeps serving the last snapshot when an inverter stops reporting, so
    # freshness cannot be inferred from the values themselves. `lost` is the only
    # unambiguous signal: the timestamp fields in the same payload mix the plant's
    # timezone with the server's, and reading them as one would make stale data
    # look fresh.
    for path, value in deep_values(data):
        if path.split(".")[-1] != "lost":
            continue
        if isinstance(value, bool):
            if value:
                return True
        elif str(value).strip().lower() == "true":
            return True
    return False


def extract_last_seen_text(data: dict[str, Any]) -> str | None:
    # Display only. Reported in the plant's local timezone, unlike the sibling
    # `time` fields on the fallback beans, so never do arithmetic across them.
    for wanted_key in ("lastUpdateTimeText", "time"):
        for path, value in deep_values(data):
            if path.split(".")[-1] != wanted_key:
                continue
            if wanted_key == "time" and "Detail" not in path:
                continue
            s = str(value).strip()
            if s and s[:2] == "20":
                return s
    return None
