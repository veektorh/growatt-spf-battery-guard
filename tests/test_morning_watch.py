import datetime as dt
import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from growatt_guard import state
from growatt_guard.cli import build_parser
from growatt_guard.morning_watch import (
    command_morning_watch,
    evaluate_morning_watch,
    format_morning_watch,
    morning_window,
    parse_note,
)
from growatt_guard.notifications import embed_morning_watch

WAT = dt.timezone(dt.timedelta(hours=1))
DAY = dt.date(2026, 12, 4)  # a Friday
WINDOWS = [
    {"days": "weekdays", "start": "08:00", "end": "11:00"},
    {"days": "weekdays", "start": "15:00", "end": "18:00"},
    {"days": "weekends", "start": "08:00", "end": "11:00"},
]
PLAN_NOTE = (
    "365min, 12.7h to sunrise, planned_min=365, target_soc=83.5417, sunrise_target_soc=45, "
    "planned_load_w=1789, planned_load_source=hourly profile median (weekday, 12.72h), "
    "planned_charge_rate_w=1950, plan_kind=reserve, morning_target_soc=45"
)


def audit(clock, command, action, soc="", threshold="", category="", note="", day=DAY, dry_run="false"):
    return {
        "timestamp": f"{day.isoformat()}T{clock}:05",
        "command": command,
        "soc": str(soc),
        "threshold": str(threshold),
        "weather_category": category,
        "previous_mode": "SBU priority [0]",
        "action": action,
        "dry_run": dry_run,
        "result": "ok",
        "note": note,
    }


def sample(clock, soc, grid_v=230.0, pv_w=0.0, load_w=1500.0, day=DAY):
    return {
        "timestamp": f"{day.isoformat()}T{clock}:00+01:00",
        "soc": soc,
        "grid_v": grid_v,
        "pv_w": pv_w,
        "load_w": load_w,
    }


def clean_night(plan_note=PLAN_NOTE):
    yesterday = DAY - dt.timedelta(days=1)
    rows = [
        audit("18:00", "auto-topup-check", "auto-topup-started", 44, note=plan_note, day=yesterday),
        audit("00:06", "topup-complete-check", "topup-target-reached", 83),
        audit("06:00", "preserve-battery", "no-change", 52, 35, "sunny"),
        audit("06:30", "preserve-battery", "no-change", 49, 35, "sunny"),
        audit("06:40", "preserve-battery", "no-change", 48, 35, "sunny"),
        audit("07:00", "preserve-battery", "no-change", 46, 35, "normal"),
    ]
    samples = [
        sample("06:40", 48),
        sample("07:45", 45, pv_w=900, load_w=1100),
        sample("07:58", 44, pv_w=1200, load_w=1000),
        sample("08:10", 44, grid_v=0.0, pv_w=2600, load_w=860),
        sample("08:25", 46, grid_v=0.0, pv_w=2800, load_w=900),
        sample("11:05", 70, pv_w=3000, load_w=1200),
    ]
    return rows, samples


def watches(result):
    return [trigger["watch"] for trigger in result["triggers"]]


class HelperTests(unittest.TestCase):
    def test_parse_note_ignores_free_text(self):
        fields = parse_note(PLAN_NOTE)
        self.assertEqual(fields["target_soc"], "83.5417")
        self.assertEqual(fields["sunrise_target_soc"], "45")
        self.assertEqual(fields["planned_load_source"], "hourly profile median (weekday")

    def test_morning_window_is_first_window_before_noon(self):
        self.assertEqual(morning_window(WINDOWS, DAY)["start"], "08:00")
        afternoon_only = [{"days": "all", "start": "15:00", "end": "18:00"}]
        self.assertIsNone(morning_window(afternoon_only, DAY))


class EvaluateTests(unittest.TestCase):
    def evaluate(self, rows, samples):
        return evaluate_morning_watch(rows, samples, WINDOWS, day=DAY, tz=WAT)

    def test_clean_morning_fires_nothing(self):
        result = self.evaluate(*clean_night())
        self.assertEqual(result["triggers"], [])
        facts = result["facts"]
        self.assertEqual(facts["morning_holds"], 0)
        self.assertEqual(facts["threshold"], 35.0)
        self.assertEqual(facts["sunrise_soc"], 48)
        self.assertEqual(facts["cut_soc"], 44)
        self.assertIn("Clean", format_morning_watch(result))

    def test_n5_deferred_completion(self):
        rows, samples = clean_night()
        rows.append(audit("06:52", "topup-complete-check", "topup-complete-deferred", 41))
        rows.append(audit("07:55", "return-sbu", "switch-to-sbu", 44))
        result = self.evaluate(rows, samples)
        self.assertEqual(watches(result), ["N5"])
        self.assertIn("07:55: switch-to-sbu", result["triggers"][0]["detail"])

    def test_n29_two_morning_holds(self):
        rows, samples = clean_night()
        rows[2] = audit("06:00", "preserve-battery", "switch-to-utility", 42, 45, "rainy/cloudy")
        rows[5] = audit("07:00", "preserve-battery", "switch-to-utility", 47, 45, "rainy/cloudy")
        result = self.evaluate(rows, samples)
        # The 44% cut start is also under the 45% threshold the 07:00 job used.
        self.assertEqual(watches(result), ["N29", "N30"])
        self.assertEqual(result["facts"]["morning_holds"], 2)

    def test_single_hold_is_clean(self):
        rows, samples = clean_night()
        rows[5] = audit("07:00", "preserve-battery", "switch-to-utility", 43, 45, "rainy/cloudy")
        samples = [dict(row) for row in samples]
        for row in samples:
            row["soc"] = max(row["soc"], 48)
        self.assertEqual(self.evaluate(rows, samples)["triggers"], [])

    def test_n30_cut_starts_below_threshold(self):
        rows, samples = clean_night()
        samples = [sample("07:58", 33, pv_w=500, load_w=1400), sample("08:10", 32, grid_v=0.0)]
        result = self.evaluate(rows, samples)
        self.assertIn("N30", watches(result))
        detail = result["triggers"][watches(result).index("N30")]["detail"]
        self.assertIn("33% at the scheduled 08:00 start", detail)
        self.assertIn("normal 35%", detail)

    def test_n31_sunny_morning_with_pv_below_load(self):
        rows, samples = clean_night()
        rows[5] = audit("07:00", "preserve-battery", "no-change", 46, 35, "sunny")
        samples = [
            sample("07:58", 34),
            sample("08:05", 33, grid_v=0.0, pv_w=500, load_w=1100),
            sample("08:20", 32, grid_v=0.0, pv_w=600, load_w=1100),
            sample("08:40", 31, grid_v=0.0, pv_w=700, load_w=1100),
            sample("09:00", 32, grid_v=0.0, pv_w=2000, load_w=1100),
        ]
        result = self.evaluate(rows, samples)
        self.assertEqual(watches(result), ["N30", "N31"])
        self.assertIn("08:05 to 08:40 (35 min)", result["triggers"][1]["detail"])

    def test_n31_needs_the_cut_under_the_threshold(self):
        rows, samples = clean_night()
        rows[5] = audit("07:00", "preserve-battery", "no-change", 46, 35, "sunny")
        samples = [
            sample("07:58", 40),
            sample("08:05", 40, grid_v=0.0, pv_w=500, load_w=1100),
            sample("08:20", 39, grid_v=0.0, pv_w=600, load_w=1100),
            sample("08:40", 39, grid_v=0.0, pv_w=700, load_w=1100),
        ]
        self.assertEqual(self.evaluate(rows, samples)["triggers"], [])

    def test_sunrise_shortfall_only_when_plan_not_clamped(self):
        rows, samples = clean_night()
        samples[0] = sample("06:40", 40)
        self.assertEqual(watches(self.evaluate(rows, samples)), ["sunrise"])
        clamped = PLAN_NOTE.replace("target_soc=83.5417", "target_soc=100")
        rows, _ = clean_night(clamped)
        self.assertEqual(self.evaluate(rows, samples)["triggers"], [])

    def test_skips_and_dry_runs(self):
        rows, samples = clean_night()
        rows.append(audit("06:30", "topup-complete-check", "lock-skip", note="held_by=preserve-battery"))
        rows.append(audit("02:20", "auto-topup-check", "topup-skipped-short", 69, note="2.7min < minimum 20min"))
        rows.append(audit("07:55", "return-sbu", "lock-skip", note="held_by=topup-complete-check"))
        rows.append(audit("05:00", "preserve-battery", "switch-to-utility", 40, 35, "normal", dry_run="true"))
        rows.append(audit("07:30", "preserve-battery", "switch-to-utility", 45, 35, "normal", dry_run="true"))
        self.assertEqual(watches(self.evaluate(rows, samples)), ["lock-skip"])
        # A confirmed SBU return right after the skip clears it.
        rows.append(audit("07:56", "return-sbu", "switch-to-sbu", 44))
        self.assertEqual(self.evaluate(rows, samples)["triggers"], [])

    def test_rows_outside_the_night_are_ignored(self):
        rows, samples = clean_night()
        rows.append(audit("11:30", "topup-complete-check", "topup-complete-deferred", 41))
        rows.append(audit("11:00", "topup-complete-check", "topup-complete-deferred", 41, day=DAY - dt.timedelta(days=1)))
        self.assertEqual(self.evaluate(rows, samples)["triggers"], [])

    def test_embed_lists_each_trigger(self):
        rows, samples = clean_night()
        rows.append(audit("06:52", "topup-complete-check", "topup-complete-deferred", 41))
        embed = embed_morning_watch(self.evaluate(rows, samples))
        self.assertIn("2026-12-04", embed["title"])
        self.assertTrue(embed["fields"][0]["name"].startswith("[N5]"))


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        tmp = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        previous_state_dir = state.STATE_DIR
        state.configure_state_dir(tmp / "state")
        self.addCleanup(state.configure_state_dir, previous_state_dir)
        self.audit_file = tmp / "mode_decisions.csv"
        self.metrics_file = tmp / "dashboard_metrics.jsonl"
        for target, value in (
            ("growatt_guard.audit.MODE_AUDIT_FILE", self.audit_file),
            ("growatt_guard.dashboard_metrics.DASHBOARD_METRICS_FILE", self.metrics_file),
        ):
            patcher = patch(target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        schedule = {"timezone": "Africa/Lagos", "active_profile": "test", "outage_windows": WINDOWS}
        patcher = patch("growatt_guard.morning_watch.validate_schedule", return_value=schedule)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.sent = []
        patcher = patch(
            "growatt_guard.morning_watch.send_discord_embed",
            side_effect=lambda config, embed: self.sent.append(embed) or True,
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def write(self, rows, samples):
        import csv

        from growatt_guard.audit import MODE_AUDIT_FIELDS

        with self.audit_file.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=MODE_AUDIT_FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        self.metrics_file.write_text("".join(json.dumps(row) + "\n" for row in samples), encoding="utf-8")

    def run_command(self, **kwargs):
        config = type("C", (), {"dry_run": False, "weather_timezone": "Africa/Lagos"})()
        out = StringIO()
        with redirect_stdout(out):
            self.assertEqual(
                command_morning_watch(config, now=dt.datetime(2026, 12, 4, 12, 20, tzinfo=WAT), **kwargs), 0
            )
        return out.getvalue()

    def test_clean_morning_posts_nothing_but_records_the_run(self):
        self.write(*clean_night())
        output = self.run_command(date="2026-12-04", notify=True)
        self.assertIn("Clean", output)
        self.assertEqual(self.sent, [])
        self.assertEqual(state.read_morning_watch_state()["last_date"], "2026-12-04")

    def test_fired_morning_posts_once(self):
        rows, samples = clean_night()
        rows.append(audit("06:52", "topup-complete-check", "topup-complete-deferred", 41))
        self.write(rows, samples)
        self.run_command(date="2026-12-04", notify=True)
        self.assertEqual(len(self.sent), 1)
        output = self.run_command(date="2026-12-04", notify=True)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("already ran", output)
        self.assertEqual(state.read_morning_watch_state()["fired"], ["N5"])

    def test_without_notify_only_prints(self):
        rows, samples = clean_night()
        rows.append(audit("06:52", "topup-complete-check", "topup-complete-deferred", 41))
        self.write(rows, samples)
        output = self.run_command(date="2026-12-04", json_output=True)
        self.assertEqual(json.loads(output)["triggers"][0]["watch"], "N5")
        self.assertEqual(self.sent, [])
        self.assertIsNone(state.read_morning_watch_state())

    def test_cli_parses_the_command(self):
        args = build_parser().parse_args(["morning-watch", "--date", "2026-12-04", "--notify"])
        self.assertEqual((args.command, args.date, args.notify, args.json), ("morning-watch", "2026-12-04", True, False))


if __name__ == "__main__":
    unittest.main()
