import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path

from growatt_guard.daily_generation import (
    build_daily_energy_view,
    build_energy_rankings,
    finalize_completed_daily_generation,
    merge_daily_generation,
    read_daily_generation,
)
from growatt_guard.exceptions import GrowattGuardError


class DailyGenerationTests(unittest.TestCase):
    def test_finalizes_only_completed_days_with_a_late_sample(self):
        rows = [
            {"timestamp": "2026-08-11T19:45:00+01:00", "pv_today_kwh": 18.1},
            {"timestamp": "2026-08-11T20:15:00+01:00", "pv_today_kwh": 18.4},
            {"timestamp": "2026-08-12T20:15:00+01:00", "pv_today_kwh": 19.2},
            {"timestamp": "2026-08-13T20:15:00+01:00", "pv_today_kwh": 5.0},
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            ledger = Path(tmpdir) / "daily_generation.jsonl"
            added, conflicts = finalize_completed_daily_generation(
                rows,
                now=dt.datetime(2026, 8, 13, 21, 0, tzinfo=dt.timezone(dt.timedelta(hours=1))),
                path=ledger,
            )
            saved = read_daily_generation(ledger)

        self.assertEqual(added, 1)
        self.assertEqual(conflicts, ())
        self.assertEqual(saved[0]["date"], "2026-08-12")
        self.assertEqual(saved[0]["generated_wh"], 19200)
        self.assertEqual(saved[0]["source"], "growatt-observability")

    def test_seeded_ledger_advances_forward_through_available_completed_days(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ledger = Path(tmpdir) / "daily_generation.jsonl"
            merge_daily_generation(
                {dt.date(2026, 8, 10): 17000}, source="growatt-history", path=ledger
            )
            added, _ = finalize_completed_daily_generation(
                [
                    {"timestamp": "2026-08-11T20:15:00+01:00", "pv_today_kwh": 18.4},
                    {"timestamp": "2026-08-12T20:15:00+01:00", "pv_today_kwh": 19.2},
                ],
                now=dt.datetime(2026, 8, 13, 21, 0, tzinfo=dt.timezone(dt.timedelta(hours=1))),
                path=ledger,
            )
            saved = read_daily_generation(ledger)

        self.assertEqual(added, 2)
        self.assertEqual([row["date"] for row in saved], ["2026-08-10", "2026-08-11", "2026-08-12"])

    def test_ignores_stale_carry_over_from_the_previous_day(self):
        rows = [
            {"timestamp": "2026-10-04T23:45:00+01:00", "pv_today_kwh": 16.2},
            # Growatt kept serving the 10-04 total after midnight, then reset.
            {"timestamp": "2026-10-05T00:15:00+01:00", "pv_today_kwh": 16.2},
            {"timestamp": "2026-10-05T00:30:00+01:00", "pv_today_kwh": 0.1},
            {"timestamp": "2026-10-05T23:45:00+01:00", "pv_today_kwh": 11.2},
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            ledger = Path(tmpdir) / "daily_generation.jsonl"
            merge_daily_generation(
                {dt.date(2026, 10, 4): 16200}, source="growatt-history", path=ledger
            )
            added, _ = finalize_completed_daily_generation(
                rows,
                now=dt.datetime(2026, 10, 6, 0, 5, tzinfo=dt.timezone(dt.timedelta(hours=1))),
                path=ledger,
            )
            saved = read_daily_generation(ledger)

        self.assertEqual(added, 1)
        self.assertEqual(saved[-1]["date"], "2026-10-05")
        self.assertEqual(saved[-1]["generated_wh"], 11200)

    def test_all_day_stale_counter_is_not_recorded(self):
        rows = [
            {"timestamp": "2026-10-05T00:15:00+01:00", "pv_today_kwh": 16.2},
            {"timestamp": "2026-10-05T12:00:00+01:00", "pv_today_kwh": 16.2},
            {"timestamp": "2026-10-05T23:45:00+01:00", "pv_today_kwh": 16.2},
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            ledger = Path(tmpdir) / "daily_generation.jsonl"
            merge_daily_generation(
                {dt.date(2026, 10, 4): 16200}, source="growatt-history", path=ledger
            )
            added, _ = finalize_completed_daily_generation(
                rows,
                now=dt.datetime(2026, 10, 6, 0, 5, tzinfo=dt.timezone(dt.timedelta(hours=1))),
                path=ledger,
            )
            saved = read_daily_generation(ledger)

        self.assertEqual(added, 0)
        self.assertEqual([row["date"] for row in saved], ["2026-10-04"])

    def test_merge_is_idempotent_and_strict_conflicts_fail_closed(self):
        day = dt.date(2026, 8, 11)
        with tempfile.TemporaryDirectory() as tmpdir:
            ledger = Path(tmpdir) / "daily_generation.jsonl"
            self.assertEqual(
                merge_daily_generation({day: 18400}, source="growatt-history", path=ledger)[0],
                1,
            )
            self.assertEqual(
                merge_daily_generation({day: 18400}, source="growatt-history", path=ledger)[0],
                0,
            )
            with self.assertRaisesRegex(GrowattGuardError, "conflicts"):
                merge_daily_generation(
                    {day: 18500}, source="growatt-history", strict=True, path=ledger
                )

    def test_malformed_existing_ledger_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ledger = Path(tmpdir) / "daily_generation.jsonl"
            ledger.write_text('{"date":"2026-08-11"}\n', encoding="utf-8")
            with self.assertRaisesRegex(GrowattGuardError, "generated_wh"):
                merge_daily_generation(
                    {dt.date(2026, 8, 12): 1000}, source="growatt-history", path=ledger
                )
            self.assertEqual(json.loads(ledger.read_text(encoding="utf-8"))["date"], "2026-08-11")


if __name__ == "__main__":
    unittest.main()


class DailyEnergyViewTests(unittest.TestCase):
    def test_records_load_and_utility_counters_beside_generation(self):
        rows = [
            {
                "timestamp": "2026-08-11T20:15:00+01:00",
                "pv_today_kwh": 18.4,
                "load_today_kwh": 12.5,
                "grid_today_kwh": 3.1,
                "charge_today_kwh": 6.2,
                "discharge_today_kwh": 4.4,
            },
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            ledger = Path(tmpdir) / "daily_generation.jsonl"
            finalize_completed_daily_generation(
                rows,
                now=dt.datetime(2026, 8, 12, 9, 0, tzinfo=dt.timezone(dt.timedelta(hours=1))),
                path=ledger,
            )
            saved = read_daily_generation(ledger)

        self.assertEqual(saved[0]["generated_wh"], 18400)
        self.assertEqual(saved[0]["load_wh"], 12500)
        self.assertEqual(saved[0]["utility_wh"], 3100)
        self.assertEqual(saved[0]["charge_wh"], 6200)
        self.assertEqual(saved[0]["discharge_wh"], 4400)

    def test_records_capped_minutes_and_peak_pv_for_the_day(self):
        rows = [
            {"timestamp": "2026-11-20T12:00:00+01:00", "pv_today_kwh": 10.0, "soc": 90, "pv_w": 5185, "load_w": 1500},
            {"timestamp": "2026-11-20T12:15:00+01:00", "pv_today_kwh": 11.0, "soc": 97, "pv_w": 2413, "load_w": 2322},
            {"timestamp": "2026-11-20T12:30:00+01:00", "pv_today_kwh": 11.5, "soc": 98, "pv_w": 1268, "load_w": 1202},
            {"timestamp": "2026-11-20T12:45:00+01:00", "pv_today_kwh": 12.0, "soc": 98, "pv_w": 1360, "load_w": 1284},
            {"timestamp": "2026-11-20T23:54:00+01:00", "pv_today_kwh": 24.7, "soc": 80, "pv_w": 0, "load_w": 1600},
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            ledger = Path(tmpdir) / "daily_generation.jsonl"
            finalize_completed_daily_generation(
                rows,
                now=dt.datetime(2026, 11, 21, 0, 10, tzinfo=dt.timezone(dt.timedelta(hours=1))),
                path=ledger,
            )
            saved = read_daily_generation(ledger)

        self.assertEqual(saved[0]["generated_wh"], 24700)
        self.assertEqual(saved[0]["capped_min"], 30)
        self.assertEqual(saved[0]["peak_pv_w"], 5185)

    def test_negative_capped_minutes_in_the_ledger_fail_closed(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ledger = Path(tmpdir) / "daily_generation.jsonl"
            ledger.write_text(
                json.dumps({"date": "2026-11-20", "generated_wh": 24700, "capped_min": -5}) + "\n",
                encoding="utf-8",
            )
            with self.assertRaises(GrowattGuardError):
                read_daily_generation(ledger)

    def test_month_totals_report_missing_metrics_as_none(self):
        rows = [
            {"date": "2026-09-30", "generated_wh": 28000},
            {"date": "2026-10-01", "generated_wh": 31000},
            {"date": "2026-10-02", "generated_wh": 12000, "load_wh": 21000, "utility_wh": 4000},
            {"date": "2026-11-01", "generated_wh": 22000, "load_wh": 18000, "utility_wh": 0},
        ]

        view = build_daily_energy_view(rows, today=dt.date(2026, 11, 12))

        by_month = {row["month"]: row for row in view["months"]}
        self.assertEqual(by_month["2026-09"]["solar_kwh"], 28.0)
        self.assertIsNone(by_month["2026-09"]["load_kwh"])
        self.assertIsNone(by_month["2026-09"]["utility_kwh"])
        self.assertEqual(by_month["2026-10"]["solar_kwh"], 43.0)
        self.assertEqual(by_month["2026-10"]["load_kwh"], 21.0)
        self.assertEqual(by_month["2026-10"]["utility_kwh"], 4.0)
        self.assertTrue(by_month["2026-10"]["complete"])
        self.assertFalse(by_month["2026-11"]["complete"])
        self.assertEqual(by_month["2026-11"]["utility_kwh"], 0.0)
        self.assertEqual([row["date"] for row in view["days"]], [row["date"] for row in rows])
        self.assertEqual(
            view["days"][-1],
            {"date": "2026-11-01", "solar_kwh": 22.0, "load_kwh": 18.0, "utility_kwh": 0.0},
        )
        self.assertIsNone(view["days"][0]["load_kwh"])

    def test_energy_rankings_orders_best_solar_months_and_computes_records(self):
        from growatt_guard.dashboard import _render_energy_rankings_panel

        rows = [
            # April (2 days): 30.0 kWh/d solar (best), 36.0 kWh/d load, 10.0 kWh/d utility
            {"date": "2026-04-06", "generated_wh": 32000, "load_wh": 38000, "utility_wh": 8000},   # Mon
            {"date": "2026-04-11", "generated_wh": 28000, "load_wh": 34000, "utility_wh": 12000},  # Sat
            # July (2 days): 18.0 kWh/d solar (worst), 32.0 kWh/d load, 16.0 kWh/d utility
            {"date": "2026-07-06", "generated_wh": 20000, "load_wh": 30000, "utility_wh": 14000},  # Mon
            {"date": "2026-07-12", "generated_wh": 16000, "load_wh": 34000, "utility_wh": 18000},  # Sun
            # December MTD (1 day): 24.0 kWh/d solar, 42.0 kWh/d load, 20.0 kWh/d utility
            {"date": "2026-12-19", "generated_wh": 24000, "load_wh": 42000, "utility_wh": 20000},  # Sat
        ]
        view = build_daily_energy_view(rows, today=dt.date(2026, 12, 20))
        rankings = build_energy_rankings(view)

        # Months ordered best solar/day -> worst solar/day
        self.assertEqual([m["month"] for m in rankings["months"]], ["2026-04", "2026-12", "2026-07"])
        self.assertEqual(rankings["months"][0]["solar_per_day_kwh"], 30.0)
        self.assertEqual(rankings["months"][-1]["solar_per_day_kwh"], 18.0)
        self.assertFalse(rankings["months"][1]["complete"])

        # Overall averages & weekday/weekend split
        avg = rankings["averages"]
        self.assertEqual(avg["days"], 5)
        self.assertEqual(avg["solar_per_day_kwh"], 24.0)
        self.assertEqual(avg["load_per_day_kwh"], 35.6)
        self.assertEqual(avg["utility_per_day_kwh"], 14.4)
        self.assertEqual(avg["weekday_load_per_day_kwh"], 34.0)  # (38 + 30) / 2
        self.assertEqual(avg["weekend_load_per_day_kwh"], 36.7)  # (34 + 34 + 42) / 3

        # Records
        rec = rankings["records"]
        self.assertEqual(rec["best_solar_month"], {"month": "2026-04", "kwh_per_day": 30.0})
        self.assertEqual(rec["worst_solar_month"], {"month": "2026-07", "kwh_per_day": 18.0})
        self.assertEqual(rec["best_solar_day"], {"date": "2026-04-06", "kwh": 32.0})
        self.assertEqual(rec["worst_solar_day"], {"date": "2026-07-12", "kwh": 16.0})
        self.assertEqual(rec["highest_load_day"], {"date": "2026-12-19", "kwh": 42.0})
        self.assertEqual(rec["lowest_load_day"], {"date": "2026-07-06", "kwh": 30.0})
        self.assertEqual(rec["lowest_utility_day"], {"date": "2026-04-06", "kwh": 8.0})
        self.assertEqual(rec["highest_utility_day"], {"date": "2026-12-19", "kwh": 20.0})

        # HTML rendering
        rendered = _render_energy_rankings_panel(rankings)
        self.assertIn('id="energy-rankings"', rendered)
        self.assertIn('data-rank-sort="solar"', rendered)
        self.assertIn('data-rank-sort="utility"', rendered)
        self.assertIn("(MTD)", rendered)
        self.assertIn("2026-04-06 (32.0 kWh)", rendered)
        self.assertIn('class="share-bar"', rendered)
        self.assertIn("Best Solar Day", rendered)
        self.assertEqual(_render_energy_rankings_panel({"months": []}), "")
