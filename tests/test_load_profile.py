import datetime as dt
import os
import unittest
from unittest.mock import patch

from growatt_guard.cli import build_parser
from growatt_guard.config import load_config, validate_config
from growatt_guard.load_profile import (
    LOAD_PROFILE_HISTORY_DAYS,
    RECENCY_BLEND_WEIGHT,
    band_planner_night,
    build_load_profile_report,
    command_load_profile,
    format_load_profile_report,
    hourly_load_profile,
    percentile,
    planning_night_load,
    pre_cut_load_basis,
    project_load,
    recent_overnight_multiplier,
)

WAT = dt.timezone(dt.timedelta(hours=1))


def _readings(day: dt.date, hour: int, watts: float, count: int = 4):
    return [
        {
            "timestamp": dt.datetime.combine(day, dt.time(hour, 5 + 14 * index), tzinfo=WAT).isoformat(),
            "load_w": watts,
        }
        for index in range(count)
    ]


def _days(count: int, hour_watts: dict[int, list[float]], first=dt.date(2026, 11, 9)):
    rows = []
    for offset in range(count):
        day = first + dt.timedelta(days=offset)
        for hour, watts in hour_watts.items():
            rows.extend(_readings(day, hour, watts[offset % len(watts)]))
    return rows


class PreCutLoadBasisTests(unittest.TestCase):
    """A transient outPutPower spike must not decide the pre-cut hold (N26)."""

    NOW = dt.datetime(2026, 11, 23, 7, 0, tzinfo=WAT)

    def _rows(self, watts_by_day, hour=7):
        return _days(len(watts_by_day), {hour: list(watts_by_day)})

    def test_spike_is_replaced_by_the_hour_median(self):
        rows = self._rows([1400, 1500, 1300, 1500])
        load_w, note = pre_cut_load_basis(4611, rows, now=self.NOW, tz=WAT)
        self.assertEqual(load_w, 1450)
        self.assertIn("07:00 hourly profile median 1450 W", note)
        self.assertIn("3.1x", note)

    def test_reading_inside_the_band_is_kept(self):
        rows = self._rows([1400, 1500, 1300, 1500])
        self.assertEqual(pre_cut_load_basis(1500, rows, now=self.NOW, tz=WAT), (1500, None))

    def test_reading_at_the_ratio_boundary_is_kept(self):
        rows = self._rows([1400, 1500, 1300, 1500])
        high_w = hourly_load_profile(rows, tz=WAT)[7]["high_w"]
        boundary = 1.5 * high_w
        self.assertEqual(pre_cut_load_basis(boundary, rows, now=self.NOW, tz=WAT), (boundary, None))

    def test_quiet_reading_is_never_raised(self):
        rows = self._rows([2000, 2100, 2200, 2100])
        self.assertEqual(pre_cut_load_basis(400, rows, now=self.NOW, tz=WAT), (400, None))

    def test_hour_without_enough_days_keeps_the_sample(self):
        rows = self._rows([1400, 1500])
        self.assertEqual(pre_cut_load_basis(4611, rows, now=self.NOW, tz=WAT), (4611, None))

    def test_missing_history_and_empty_sample_pass_through(self):
        self.assertEqual(pre_cut_load_basis(4611, [], now=self.NOW, tz=WAT), (4611, None))
        self.assertEqual(pre_cut_load_basis(None, [], now=self.NOW, tz=WAT), (None, None))
        self.assertEqual(pre_cut_load_basis(0, [], now=self.NOW, tz=WAT), (0, None))

    def test_other_hours_do_not_supply_the_substitute(self):
        rows = self._rows([1400, 1500, 1300, 1500], hour=9)
        self.assertEqual(pre_cut_load_basis(4611, rows, now=self.NOW, tz=WAT), (4611, None))


class PercentileTests(unittest.TestCase):
    def test_linear_interpolation(self):
        self.assertEqual(percentile([1000.0], 20), 1000.0)
        self.assertEqual(percentile([1000.0, 2000.0], 50), 1500.0)
        self.assertAlmostEqual(percentile([1000.0, 1100.0, 1200.0, 1300.0, 2000.0], 80), 1440.0)


class HourlyProfileTests(unittest.TestCase):
    def test_median_range_and_readiness(self):
        rows = _days(5, {20: [2000, 2200, 2100, 1900, 3000], 3: [1600]})
        rows += _days(2, {12: [1200]})
        profile = hourly_load_profile(rows, tz=WAT)
        self.assertEqual(profile[20]["median_w"], 2100)
        self.assertEqual(profile[20]["days"], 5)
        self.assertTrue(profile[20]["ready"])
        self.assertEqual((profile[20]["low_w"], profile[20]["high_w"]), (1980, 2360))
        self.assertFalse(profile[12]["ready"])
        self.assertEqual(profile[5], {"days": 0, "ready": False})

    def test_hour_with_a_single_reading_does_not_count(self):
        rows = _days(3, {20: [2000]})
        rows += [{"timestamp": "2026-11-12T20:30:00+01:00", "load_w": 9000}]
        self.assertEqual(hourly_load_profile(rows, tz=WAT)[20]["days"], 3)

    def test_night_type_keeps_the_night_a_sample_belongs_to(self):
        friday, saturday, sunday = dt.date(2026, 11, 13), dt.date(2026, 11, 14), dt.date(2026, 11, 15)
        rows = _readings(friday, 23, 1500) + _readings(saturday, 0, 700)
        rows += _readings(saturday, 23, 2100) + _readings(sunday, 0, 1900)
        weekend = hourly_load_profile(rows, tz=WAT, night_type="weekend")
        self.assertEqual((weekend[23]["median_w"], weekend[23]["days"]), (2100, 1))
        self.assertEqual((weekend[0]["median_w"], weekend[0]["days"]), (1900, 1))
        weekday = hourly_load_profile(rows, tz=WAT, night_type="weekday")
        self.assertEqual((weekday[23]["median_w"], weekday[23]["days"]), (1500, 1))
        self.assertEqual((weekday[0]["median_w"], weekday[0]["days"]), (700, 1))

    def test_skips_missing_and_bad_values(self):
        rows = _days(3, {20: [2000]})
        rows += [
            {"timestamp": "2026-11-09T20:40:00+01:00", "load_w": None},
            {"timestamp": "2026-11-09T20:41:00+01:00", "load_w": True},
            {"timestamp": "bad", "load_w": 5000},
        ]
        self.assertEqual(hourly_load_profile(rows, tz=WAT)[20]["median_w"], 2000)


class ProjectionTests(unittest.TestCase):
    def setUp(self):
        self.profile = {
            hour: {"ready": True, "median_w": 1000 + hour, "low_w": 900, "high_w": 1200, "days": 5}
            for hour in range(24)
        }

    def test_partial_hours_at_both_ends(self):
        start = dt.datetime(2026, 11, 18, 20, 30, tzinfo=WAT)
        projection = project_load(self.profile, start, 1.5)
        # Half of 20:00 (1020 W) and all of 21:00 (1021 W).
        self.assertEqual(projection["median_wh"], round(1020 * 0.5 + 1021))
        self.assertEqual(projection["low_wh"], 1350)
        self.assertEqual(projection["rate_w"], round((1020 * 0.5 + 1021) / 1.5))

    def test_gap_returns_none(self):
        self.profile[2]["ready"] = False
        start = dt.datetime(2026, 11, 18, 18, 0, tzinfo=WAT)
        self.assertIsNone(project_load(self.profile, start, 12))
        self.assertIsNotNone(project_load(self.profile, start, 4))
        self.assertIsNone(project_load(self.profile, start, 0))


class PlanningNightLoadTests(unittest.TestCase):
    """The reserve plan prefers the hour-of-day profile, then the bands."""

    def _nights(self, days: int, evening: float, overnight: float, first=dt.date(2026, 11, 9)):
        rows = []
        for offset in range(days):
            evening_day = first + dt.timedelta(days=offset)
            morning = evening_day + dt.timedelta(days=1)
            for hour in range(19, 24):
                rows.extend(_readings(evening_day, hour, evening))
            for hour in range(0, 7):
                rows.extend(_readings(morning, hour, overnight))
        return rows

    def test_uses_the_hourly_profile_when_every_hour_is_ready(self):
        rows = self._nights(4, 1800, 1500)
        history = [
            {"day_type": "weekday", "rate_w": 2000, "bands": {
                "evening": {"rate_w": 2100, "sample_count": 10},
                "overnight": {"rate_w": 1600, "sample_count": 20},
            }},
        ]
        rate, source = planning_night_load(
            rows, history, now=dt.datetime(2026, 11, 12, 19, 20, tzinfo=WAT), hours=11.0, tz=WAT
        )
        self.assertEqual(rate, 1627.0)
        self.assertIn("hourly profile median (weekday", source)

    def test_falls_back_to_the_bands_when_hours_are_short(self):
        rows = self._nights(2, 1800, 1500)
        history = [
            {"day_type": "weekday", "rate_w": 2000, "bands": {
                "evening": {"rate_w": 2100, "sample_count": 10},
                "overnight": {"rate_w": 1600, "sample_count": 20},
            }}
            for _ in range(4)
        ]
        rate, source = planning_night_load(
            rows, history, now=dt.datetime(2026, 11, 12, 19, 20, tzinfo=WAT), hours=11.0, tz=WAT
        )
        self.assertTrue(1600.0 < rate < 2100.0)
        self.assertNotIn("hourly", source)

    def test_falls_back_to_the_flat_night_without_bands(self):
        history = [{"day_type": "weekday", "rate_w": 1400} for _ in range(4)]
        rate, source = planning_night_load(
            [], history, now=dt.datetime(2026, 11, 12, 19, 20, tzinfo=WAT), hours=11.0, tz=WAT
        )
        self.assertEqual(rate, 1400.0)
        self.assertNotIn("hourly", source)

    def test_saturday_evening_qualifies_within_load_profile_history_window(self):
        # 2026-11-28 is a Saturday. An 8-day window only sees two prior weekend
        # nights (11-21 and 11-22) and falls back to the band planner, while the
        # 14-day window sees four (11-14, 11-15, 11-21, 11-22) and qualifies.
        saturday = dt.datetime(2026, 11, 28, 18, 0, tzinfo=WAT)
        rows = []
        for offset in range(1, LOAD_PROFILE_HISTORY_DAYS + 1):
            evening = saturday.date() - dt.timedelta(days=offset)
            morning = evening + dt.timedelta(days=1)
            for hour in range(18, 24):
                rows.extend(_readings(evening, hour, 1900))
            for hour in range(0, 7):
                rows.extend(_readings(morning, hour, 1700))

        history = [
            {"day_type": "weekend", "rate_w": 2050, "bands": {
                "evening": {"rate_w": 2200, "sample_count": 10},
                "overnight": {"rate_w": 2000, "sample_count": 20},
            }}
            for _ in range(4)
        ]

        cutoff_8d = saturday - dt.timedelta(days=8)
        rows_8d = [r for r in rows if dt.datetime.fromisoformat(r["timestamp"]) >= cutoff_8d]
        _, source_8d = planning_night_load(rows_8d, history, now=saturday, hours=12.5, tz=WAT)
        self.assertNotIn("hourly", source_8d)

        rate_14d, source_14d = planning_night_load(rows, history, now=saturday, hours=12.5, tz=WAT)
        self.assertIn("hourly profile median (weekend", source_14d)
        self.assertLess(rate_14d, 1900.0)
        self.assertGreater(rate_14d, 1700.0)

    def test_command_load_profile_reads_load_profile_history_days(self):
        with patch("growatt_guard.load_profile.validate_schedule", return_value={"timezone": "Africa/Lagos"}), \
             patch("growatt_guard.load_profile.read_dashboard_metrics_history", return_value=[]) as mock_read, \
             patch("growatt_guard.load_profile.read_discharge_rate_history", return_value=[]), \
             patch("builtins.print"):
            rc = command_load_profile(type("Cfg", (), {"weather_timezone": "Africa/Lagos"})(), json_output=True)
        self.assertEqual(rc, 0)
        self.assertEqual(mock_read.call_args.kwargs["days"], LOAD_PROFILE_HISTORY_DAYS)
        self.assertEqual(LOAD_PROFILE_HISTORY_DAYS, 14)

    def test_recency_blend_scales_up_after_heavy_night_and_down_after_quiet_night(self):
        # 5 weekday nights at 1500 W overnight, then Monday morning at 1800 W ->
        # ratio 1.20 -> mult 1.10 at w=0.5.
        rows_up = self._nights(5, 1800, 1500, first=dt.date(2026, 11, 9))
        for hour in range(0, 6):
            rows_up.extend(_readings(dt.date(2026, 11, 16), hour, 1800))
        mon_eve = dt.datetime(2026, 11, 16, 19, 0, tzinfo=WAT)
        base_rate, base_src = planning_night_load(
            rows_up, [], now=mon_eve, hours=11.0, tz=WAT, recency_weight=0.0
        )
        up_rate, up_src = planning_night_load(
            rows_up, [], now=mon_eve, hours=11.0, tz=WAT, recency_weight=0.5
        )
        self.assertNotIn("recency", base_src)
        self.assertEqual(up_rate, float(round(base_rate * 1.10)))
        self.assertIn("; recency x1.10)", up_src)

        # Quiet previous night: 1200 vs 1500 median -> ratio 0.80 -> mult 0.90 at w=0.5.
        rows_down = self._nights(5, 1800, 1500, first=dt.date(2026, 11, 9))
        for hour in range(0, 6):
            rows_down.extend(_readings(dt.date(2026, 11, 16), hour, 1200))
        down_rate, down_src = planning_night_load(
            rows_down, [], now=mon_eve, hours=11.0, tz=WAT, recency_weight=0.5
        )
        self.assertEqual(down_rate, float(round(base_rate * 0.90)))
        self.assertIn("; recency x0.90)", down_src)

    def test_recency_multiplier_clamps_extremes_and_handles_after_midnight_and_gaps(self):
        rows = self._nights(5, 1800, 1500, first=dt.date(2026, 11, 9))
        # Extreme high morning on 2026-11-16 (3000 W = 2.0x median -> clamps to 1.30 -> mult 1.15)
        for hour in range(0, 6):
            rows.extend(_readings(dt.date(2026, 11, 16), hour, 3000))
        profile = hourly_load_profile(rows, tz=WAT)
        mult_hi = recent_overnight_multiplier(
            rows, profile, now=dt.datetime(2026, 11, 16, 18, 0, tzinfo=WAT), tz=WAT, weight=0.5
        )
        self.assertAlmostEqual(mult_hi, 1.15, places=4)

        # At 01:00 on 2026-11-17, still uses completed 2026-11-16 morning (not incomplete 11-17 00:00)
        rows.extend(_readings(dt.date(2026, 11, 17), 0, 500))
        mult_after_midnight = recent_overnight_multiplier(
            rows, profile, now=dt.datetime(2026, 11, 17, 1, 0, tzinfo=WAT), tz=WAT, weight=0.5
        )
        self.assertAlmostEqual(mult_after_midnight, 1.15, places=4)

        # Extreme low morning (600 W = 0.4x median -> clamps to 0.75 -> mult 0.875)
        rows_lo = self._nights(5, 1800, 1500, first=dt.date(2026, 11, 9))
        for hour in range(0, 6):
            rows_lo.extend(_readings(dt.date(2026, 11, 16), hour, 600))
        mult_lo = recent_overnight_multiplier(
            rows_lo, hourly_load_profile(rows_lo, tz=WAT),
            now=dt.datetime(2026, 11, 16, 18, 0, tzinfo=WAT), tz=WAT, weight=0.5,
        )
        self.assertAlmostEqual(mult_lo, 0.875, places=4)

        # Sparse morning (<4 hours) returns None
        rows_sparse = self._nights(5, 1800, 1500, first=dt.date(2026, 11, 9))
        for hour in range(0, 3):
            rows_sparse.extend(_readings(dt.date(2026, 11, 16), hour, 2400))
        self.assertIsNone(
            recent_overnight_multiplier(
                rows_sparse, hourly_load_profile(rows_sparse, tz=WAT),
                now=dt.datetime(2026, 11, 16, 18, 0, tzinfo=WAT), tz=WAT, weight=0.5,
            )
        )

        # Config loading and validation reject out-of-range weight
        self.assertEqual(RECENCY_BLEND_WEIGHT, 0.5)
        with patch.dict(
            os.environ,
            {
                "GROWATT_USERNAME": "u",
                "GROWATT_PASSWORD": "p",
                "GROWATT_PLANT_ID": "1",
                "GROWATT_DEVICE_SN": "s",
                "AUTO_TOPUP_RECENCY_BLEND_WEIGHT": "1.5",
            },
            clear=True,
        ), patch("growatt_guard.config.load_dotenv", None):
            bad_cfg = load_config()
        self.assertTrue(any("AUTO_TOPUP_RECENCY_BLEND_WEIGHT" in w for w in validate_config(bad_cfg)))


class ReportTests(unittest.TestCase):
    def test_compares_night_with_band_planner(self):
        night = {hour: [2000] for hour in range(18, 22)}
        night.update({hour: [1500] for hour in (22, 23, 0, 1, 2, 3, 4, 5)})
        rows = _days(4, night)
        history = [
            {"day_type": "weekday", "rate_w": 1700, "bands": {
                "evening": {"rate_w": 2100, "sample_count": 10},
                "overnight": {"rate_w": 1600, "sample_count": 20},
            }},
            {"day_type": "weekend", "rate_w": 900, "bands": {
                "evening": {"rate_w": 900, "sample_count": 10},
                "overnight": {"rate_w": 900, "sample_count": 20},
            }},
        ]
        report = build_load_profile_report(
            rows, history, now=dt.datetime(2026, 11, 18, 21, 0, tzinfo=WAT), tz=WAT
        )
        self.assertEqual(report["night"]["start"], "2026-11-18T18:00+01:00")
        self.assertEqual(report["night"]["day_type"], "weekday")
        self.assertEqual(report["night"]["hourly"]["median_wh"], 4 * 2000 + 8 * 1500)
        self.assertEqual(report["night"]["bands"]["energy_wh"], 4 * 2100 + 8 * 1600)
        text = format_load_profile_report(report)
        self.assertIn("hourly profile: 20.0 kWh (average 1667 W)", text)
        self.assertIn("band planner:   21.2 kWh (evening 2100 W, overnight 1600 W, 1 nights)", text)
        self.assertIsNotNone(report["night"]["hourly_by_type"]["weekday"])
        self.assertIsNone(report["night"]["hourly_by_type"]["weekend"])
        self.assertIn(
            "by day type (hourly / band): weekday 20.0 / 21.2 kWh, weekend n/a / 10.8 kWh", text
        )
        self.assertIn("  12:00  no data", text)

    def test_after_midnight_uses_the_night_that_started_yesterday(self):
        report = build_load_profile_report([], [], now=dt.datetime(2026, 11, 19, 2, 0, tzinfo=WAT), tz=WAT)
        self.assertEqual(report["night"]["start"], "2026-11-18T18:00+01:00")
        self.assertIsNone(report["night"]["hourly"])
        self.assertIsNone(report["night"]["bands"])
        text = format_load_profile_report(report)
        self.assertIn("not every night hour has enough days yet", text)
        self.assertIn("no banded history for this day type", text)

    def test_band_planner_needs_both_bands(self):
        history = [{"day_type": "weekday", "bands": {"evening": {"rate_w": 2000, "sample_count": 3}}}]
        self.assertIsNone(band_planner_night(history, "weekday"))

    def test_cli_parses_load_profile(self):
        args = build_parser().parse_args(["load-profile", "--json"])
        self.assertEqual((args.command, args.json), ("load-profile", True))


if __name__ == "__main__":
    unittest.main()
