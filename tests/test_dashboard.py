import datetime as dt
import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from helpers import make_config, render_dashboard_html
from growatt_power_guard import (
    DeviceRef,
    GrowattGuardError,
    ThresholdDecision,
    command_dashboard,
    command_dashboard_refresh,
    command_dashboard_stale_alert,
    command_observability_refresh,
    read_dashboard_stale_alert_state,
)
from growatt_guard.audit import build_chart_data
from growatt_guard.dashboard import (
    append_dashboard_metric_snapshot,
    build_dashboard_daily_insights,
    build_dashboard_daily_mix,
    build_dashboard_data_payload,
    build_dashboard_data_quality,
    build_dashboard_energy_reconciliation,
    build_dashboard_history_payload,
    build_dashboard_html,
    build_dashboard_next_action,
    build_tonight_risk,
    build_dashboard_schedule_timeline,
    extract_dashboard_metric_sources,
    extract_dashboard_metrics,
    read_dashboard_metrics_history,
    _today_job_rows,
    _upcoming_override_rows,
)
from growatt_guard.dashboard_planning import _capped_solar_run, build_dashboard_recommendations
from growatt_guard.dashboard_service import dashboard_asset_for_path



class DashboardTests(unittest.TestCase):
    def test_dashboard_writes_html(self):
        # Distinct min and max: the service once passed the renderer's
        # arguments by position and the max landed in the min's slot.
        config = make_config(auto_topup_min_minutes=20, auto_topup_max_minutes=180)
        status = {
            "device": {"capacity": "50%"},
            "storage_params": {
                "outputConfig": "0",
                "storageBean": {
                    "pGrid": 0,
                    "eToUserToday": 0,
                    "epvTotal": 0,
                    "eChargeToday": 0,
                    "useEnergyToday": 0,
                },
            },
            "storage_energy_overview": {
                "eToUserToday": "13.7",
                "epvTotal": "2864.1",
                "eChargeToday": "10.5",
                "useEnergyToday": "12.5",
            },
        }
        schedule = {
            "timezone": "Africa/Lagos",
            "jobs": [{"id": "morning-preserve", "name": "Preserve", "cron": "30 6 * * *", "command": "preserve-battery"}],
        }

        with TemporaryDirectory() as tmpdir, patch(
            "growatt_guard.dashboard_service.load_context",
            return_value=(None, DeviceRef("plant123", "SN123", "storage", {}), status),
        ), patch("growatt_guard.dashboard_service.validate_schedule", return_value=schedule), patch(
            "growatt_guard.dashboard_service.validate_schedule_overrides", return_value={"dates": {}}
        ), patch(
            "growatt_guard.dashboard_service.choose_preserve_threshold",
            return_value=ThresholdDecision(50, "weather disabled; using fixed threshold 50%"),
        ), patch(
            "growatt_guard.state.GROWATT_CLOUD_FAILURE_FILE", Path(tmpdir) / "growatt_cloud_failures.json"
        ), patch(
            "growatt_guard.dashboard_metrics.DASHBOARD_METRICS_FILE", Path(tmpdir) / "dashboard_metrics.jsonl"
        ), patch("growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]), redirect_stdout(StringIO()):
            output = Path(tmpdir) / "dashboard.html"
            self.assertEqual(command_dashboard(config, str(output)), 0)
            html = output.read_text(encoding="utf-8")
            self.assertIn("function toggleDashTheme()", html)
            self.assertIn("drawLineChart(\"power-trend-chart\"", html)
            self.assertIn("drawBarChart(\"supply-energy-chart\"", html)
            self.assertNotIn("'''", html)
            dashboard_json = json.loads(output.with_suffix(".json").read_text(encoding="utf-8"))
            html_asset = dashboard_asset_for_path(output, "/dashboard.html?cache=1")
            json_asset = dashboard_asset_for_path(output, "/dashboard.json")

        self.assertIn("Growatt Dashboard", html)
        self.assertIn('rel="manifest" href="/manifest.webmanifest" crossorigin="use-credentials"', html)
        self.assertIn('rel="icon" href="/dashboard-icon.svg" type="image/svg+xml"', html)
        self.assertIn('rel="apple-touch-icon" href="/dashboard-icon-180.png"', html)
        self.assertIn('<meta name="theme-color" content="#0f1318">', html)
        self.assertIn("Solar Inverter", html)
        # One layout with four tabs; the old sidebar and second "New design" view are gone.
        for tab in ("now", "energy", "automation", "system"):
            self.assertIn(f'href="#{tab}" data-tab="{tab}"', html)
            self.assertIn(f'data-tab-panel="{tab}"', html)
        self.assertEqual(html.count("<h1>"), 1)
        for retired in (
            "sidebar-nav", "flow-stage", "layout-toggle-btn", "New design", "dashboard-night",
            "night-console", "design-dashboard", "setDashLayout", "glance-grid", "<canvas",
            "Home Status", "hero-next", "hero-subtitle", "Energy Balance",
        ):
            self.assertNotIn(retired, html)
        # Now tab: live band, three answer tiles, three charts.
        self.assertIn("Key details at a glance", html)
        for label in ("Solar Now", "Load Now", "Grid Import Now", "Battery Now", "Live load cover"):
            self.assertIn(label, html)
        self.assertIn("Bypass: Clear", html)
        for tile in ("tile-solar", "tile-battery", "tile-topup"):
            self.assertIn(f'id="{tile}"', html)
        for label in ("Solar Today", "Top-up Tonight", "Topup to Sunrise", "Sunrise In", "Tomorrow PV"):
            self.assertIn(label, html)
        for chart in ("power-trend-chart", "soc-trend-chart", "supply-energy-chart"):
            self.assertIn(f'class="chart" id="{chart}"', html)
        self.assertIn("data-stale-alert hidden", html)
        self.assertIn("Next Automation", html)
        # Energy tab.
        self.assertIn('data-energy-subview="overview"', html)
        self.assertIn('data-energy-subview="history"', html)
        self.assertIn('data-energy-subview="units"', html)
        self.assertIn('id="energy-diagnostics"', html)
        self.assertIn("Where energy came from", html)
        self.assertIn("Where energy went", html)
        self.assertIn("Grid Import Today", html)
        self.assertIn("Energy Insights", html)
        self.assertIn("Energy Outlook", html)
        self.assertIn("SBU Return Guard", html)
        self.assertIn("Estimate basis:", html)
        self.assertIn("Top-up duration:", html)
        self.assertIn("Tonight Risk Basis", html)
        self.assertIn("PV Lifetime", html)
        self.assertIn('id="battery-energy-chart"', html)
        self.assertIn('id="forecast-accuracy-chart"', html)
        self.assertIn('id="forecast-history-data"', html)
        self.assertIn("13.7 kWh", html)
        self.assertIn("2.86 MWh", html)
        self.assertIn("10.5 kWh", html)
        self.assertIn("12.5 kWh", html)
        # Automation tab.
        self.assertIn('id="estate-profile"', html)
        self.assertIn("Recommendations", html)
        self.assertIn("Automation History", html)
        self.assertIn('id="history-chart"', html)
        self.assertIn("Upcoming Overrides", html)
        self.assertIn("Recent Mode Decisions", html)
        self.assertIn("No recent mode decisions recorded.", html)
        self.assertIn("Today&#8217;s Schedule", html)
        self.assertIn("Background Monitors", html)
        self.assertIn("Thresholds and Guards", html)
        # System tab.
        self.assertIn("System Status", html)
        self.assertIn("Dashboard Health", html)
        self.assertIn("Grid Bypass", html)
        self.assertIn("Data Quality", html)
        self.assertIn("Metric source paths", html)
        self.assertIn("data-refresh-badge", html)
        self.assertIn("Cloud Streak", html)
        self.assertIn("50%", html)
        self.assertIn("SBU priority", html)
        self.assertEqual(dashboard_json["schema_version"], 1)
        self.assertEqual(
            dashboard_json["freshness"]["last_successful_growatt_read_at"],
            dashboard_json["generated_at"],
        )
        self.assertIn("last_successful_pvoutput_upload_at", dashboard_json["freshness"])
        self.assertEqual(dashboard_json["live"]["grid_today_kwh"], 13.7)
        self.assertEqual(dashboard_json["sources"]["load_today_kwh"], "storage_energy_overview.useEnergyToday")
        self.assertEqual(dashboard_json["quality"]["data"]["level"], "poor")
        self.assertNotIn("energy_balance", dashboard_json["quality"])
        self.assertIn("daily", dashboard_json["insights"])
        self.assertEqual(dashboard_json["insights"]["daily_mix"]["battery_net_title"], "Battery net unknown")
        self.assertEqual(dashboard_json["insights"]["daily_mix"]["supply_total_kwh"], 13.7)
        self.assertEqual(dashboard_json["schedule"]["next_action"]["job_id"], "morning-preserve")
        self.assertEqual(dashboard_json["schedule"]["timeline"][0]["job_id"], "morning-preserve")
        self.assertIn("tonight_risk", dashboard_json["planner"])
        self.assertIn("outlook", dashboard_json["planner"])
        self.assertIn("sunrise_basis", dashboard_json["planner"]["outlook"])
        self.assertIn("sunrise_note", dashboard_json["planner"]["outlook"])
        self.assertIn("topup_minutes", dashboard_json["planner"]["outlook"])
        self.assertIn("assistant", dashboard_json)
        self.assertIn("now_label", dashboard_json["assistant"]["status"])
        self.assertIn("tonight_level", dashboard_json["assistant"]["status"])
        self.assertIn("summary", dashboard_json["assistant"])
        self.assertIn("recommendations", dashboard_json["assistant"])
        self.assertIn("topup_status", dashboard_json["automation"])
        self.assertEqual(dashboard_json["planner"]["auto_topup_min_minutes"], 20)
        self.assertEqual(dashboard_json["device"]["soc"], 50)

        self.assertIsNotNone(html_asset)
        self.assertIsNotNone(json_asset)
        self.assertEqual(html_asset[0], 200)
        self.assertEqual(html_asset[1], "text/html; charset=utf-8")
        self.assertIn(b"Growatt Dashboard", html_asset[2])
        self.assertEqual(json_asset[0], 200)
        self.assertEqual(json_asset[1], "application/json; charset=utf-8")
        self.assertEqual(json.loads(json_asset[2])["schema_version"], 1)

    def test_dashboard_html_tolerates_missing_optional_forecast_values(self):
        class PartialThreshold:
            threshold = None
            reason = ""
            weather_category = ""

        status = {
            "device": {"capacity": "50%"},
            "storage_params": {
                "storageBean": {"outputConfig": "0", "pPv1": 700, "pPv2": 500, "outPutPower": 900},
                "storageDetailBean": {"bmsSoc": 50},
            },
        }
        schedule = {"timezone": "Africa/Lagos", "jobs": []}
        pv_forecast = {"tomorrow_kwh": None, "today_remaining_kwh": None, "panel_kwp": None}

        with patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None
        ), patch("growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None
        ), patch("growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]):
            html = render_dashboard_html(
                status,
                schedule,
                {"dates": {}},
                PartialThreshold(),
                metrics_history=[],
                pv_forecast=pv_forecast,
            )

        self.assertIn("Preserve Threshold", html)
        self.assertIn("Weather signal is unavailable.", html)
        self.assertIn("Set PANEL_KWP", html)

    def test_dashboard_surfaces_battery_temperature(self):
        class Threshold:
            threshold = 50
            reason = ""
            weather_category = ""

        status = {
            "device": {"capacity": "50%"},
            "storage_params": {
                "storageBean": {"outputConfig": "0"},
                "storageDetailBean": {
                    "bmsSoc": 50,
                    "bmsBatteryTemp": 30.799999237060547,
                    "batTemp": 0,
                },
            },
        }
        schedule = {"timezone": "Africa/Lagos", "jobs": []}

        with patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None
        ), patch("growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None
        ), patch("growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]):
            html = render_dashboard_html(status, schedule, {"dates": {}}, Threshold(), metrics_history=[])
            metrics = extract_dashboard_metrics(status)
            sources = extract_dashboard_metric_sources(status)

        self.assertIn("Battery Temperature", html)
        self.assertIn("30.8 °C", html)
        self.assertEqual(metrics["battery_temp_c"], 30.8)
        self.assertEqual(sources["battery_temp_c"], "storage_params.storageDetailBean.bmsBatteryTemp")

    def test_dashboard_next_action_finds_upcoming_job(self):
        schedule = {
            "timezone": "Africa/Lagos",
            "jobs": [
                {
                    "id": "morning-preserve",
                    "name": "Morning Preserve",
                    "cron": "30 6 * * *",
                    "command": "preserve-battery",
                }
            ],
        }

        action = build_dashboard_next_action(schedule, now=dt.datetime(2026, 6, 25, 6, 0))

        self.assertEqual(action["status"], "scheduled")
        self.assertEqual(action["job_id"], "morning-preserve")
        self.assertEqual(action["minutes_until"], 30)
        self.assertEqual(action["relative"], "in 30min")
        self.assertIn("preserve-battery", action["detail"])

    def test_dashboard_schedule_timeline_groups_recurring_jobs(self):
        schedule = {
            "timezone": "Africa/Lagos",
            "jobs": [
                {
                    "id": "morning-preserve",
                    "name": "Morning Preserve",
                    "cron": "30 6 * * *",
                    "command": "preserve-battery",
                },
                {
                    "id": "morning-return",
                    "name": "Morning Return",
                    "cron": "55 7 * * *",
                    "command": "return-sbu",
                },
                {
                    "id": "battery-alert",
                    "name": "Battery Alert",
                    "cron": "*/30 * * * *",
                    "command": "battery-alert",
                },
                {
                    "id": "auto-topup-check",
                    "name": "Auto Topup",
                    "cron": "*/20 22-23,0-2 * * *",
                    "command": "auto-topup-check",
                },
            ],
        }

        timeline = build_dashboard_schedule_timeline(
            schedule,
            {},
            now=dt.datetime(2026, 6, 25, 7, 0),
        )
        by_id = {item["job_id"]: item for item in timeline}

        self.assertEqual(by_id["morning-preserve"]["status"], "Passed")
        self.assertEqual(by_id["morning-return"]["status"], "Next")
        self.assertEqual(by_id["battery-alert"]["status"], "Monitoring")
        self.assertEqual(by_id["battery-alert"]["time"], "00:00-23:30")
        self.assertEqual(by_id["battery-alert"]["detail"], "battery-alert - every 30min")
        self.assertEqual(by_id["auto-topup-check"]["status"], "Upcoming")
        self.assertEqual(by_id["auto-topup-check"]["time"], "00:00-02:40, 22:00-23:40")

    def test_dashboard_daily_insights_compare_same_time_history(self):
        now = dt.datetime(2026, 6, 25, 9, 0)
        live = {
            "timestamp": now.isoformat(),
            "pv_today_kwh": 2.0,
            "load_today_kwh": 3.0,
            "grid_today_kwh": 0.8,
            "soc": 56,
        }
        history = [
            {"timestamp": "2026-06-22T08:45:00", "pv_today_kwh": 1.0, "load_today_kwh": 4.0, "grid_today_kwh": 2.0, "soc": 45},
            {"timestamp": "2026-06-22T09:15:00", "pv_today_kwh": 1.8, "load_today_kwh": 5.0, "grid_today_kwh": 3.0, "soc": 46},
            {"timestamp": "2026-06-23T08:55:00", "pv_today_kwh": 1.2, "load_today_kwh": 4.2, "grid_today_kwh": 2.2, "soc": 47},
            {"timestamp": "2026-06-24T08:50:00", "pv_today_kwh": 1.1, "load_today_kwh": 4.1, "grid_today_kwh": 2.1, "soc": 46},
        ]

        insights = build_dashboard_daily_insights(live, history, now=now)
        items = {item["key"]: item for item in insights["items"]}

        self.assertEqual(insights["status"], "good")
        self.assertEqual(insights["sample_days"], 3)
        self.assertEqual(items["pv_today_kwh"]["level"], "good")
        self.assertEqual(items["load_today_kwh"]["level"], "good")
        self.assertEqual(items["grid_today_kwh"]["level"], "good")
        self.assertEqual(items["soc"]["level"], "good")
        self.assertEqual(items["pv_today_kwh"]["baseline"], 1.1)
        self.assertIn("above your", items["pv_today_kwh"]["detail"])

    def test_dashboard_daily_insights_handles_zero_baseline(self):
        now = dt.datetime(2026, 6, 25, 9, 0)
        live = {
            "timestamp": now.isoformat(),
            "pv_today_kwh": 1.2,
        }
        history = [
            {"timestamp": "2026-06-23T08:55:00", "pv_today_kwh": 0.0},
            {"timestamp": "2026-06-24T08:50:00", "pv_today_kwh": 0.0},
        ]

        insights = build_dashboard_daily_insights(live, history, now=now)
        pv_item = next(item for item in insights["items"] if item["key"] == "pv_today_kwh")

        self.assertEqual(pv_item["level"], "good")
        self.assertEqual(pv_item["baseline"], 0.0)
        self.assertIsNone(pv_item["delta_pct"])
        self.assertIn("zero average", pv_item["detail"])

    def test_tonight_risk_target_includes_the_headroom_margin(self):
        live = {"soc": 40.0, "battery_net_w": 1500.0, "load_w": 1500.0}
        history = [{"rate_w": 1500, "day_type": "weekday"}] * 3

        with patch("growatt_guard.dashboard_insights.read_discharge_rate_history", return_value=history):
            without = build_tonight_risk(
                live, 30000, 20, 5.0, 3000, now=dt.datetime(2026, 11, 12, 19, 20)
            )
            with_margin = build_tonight_risk(
                live, 30000, 20, 5.0, 3000, auto_topup_headroom_soc=3.0,
                now=dt.datetime(2026, 11, 12, 19, 20),
            )

        # The policy target and therefore the risk decision are unchanged; only
        # the window is sized past it, so a completion lands above target.
        self.assertEqual(without["target_soc"], 20.0)
        self.assertEqual(with_margin["target_soc"], 20.0)
        self.assertEqual(with_margin["plan_target_soc"], 23.0)
        self.assertGreater(with_margin["topup_minutes"], without["topup_minutes"])

    def test_tonight_risk_uses_the_banded_evening_load(self):
        live = {"soc": 69.0, "battery_net_w": 2000.0, "load_w": 2000.0}
        history = [
            {
                "rate_w": 2450,
                "day_type": "weekday",
                "bands": {
                    "evening": {"rate_w": 2450, "sample_count": 6},
                    "overnight": {"rate_w": 1600, "sample_count": 8},
                },
            },
            {
                "rate_w": 2350,
                "day_type": "weekday",
                "bands": {
                    "evening": {"rate_w": 2350, "sample_count": 5},
                    "overnight": {"rate_w": 1500, "sample_count": 7},
                },
            },
            {
                "rate_w": 2550,
                "day_type": "weekday",
                "bands": {
                    "evening": {"rate_w": 2550, "sample_count": 4},
                    "overnight": {"rate_w": 1700, "sample_count": 9},
                },
            },
        ]

        with patch("growatt_guard.dashboard_insights.read_discharge_rate_history", return_value=history):
            risk = build_tonight_risk(
                live,
                battery_capacity_wh=30000,
                battery_bms_cutoff_soc=20,
                hours_to_sunrise=11.2,
                battery_charge_rate_w=1950,
                now=dt.datetime(2026, 11, 12, 18, 20, tzinfo=dt.timezone.utc),
                tz=dt.timezone(dt.timedelta(hours=1)),
            )

        self.assertIn("weekday bands", risk["detail"])
        self.assertAlmostEqual(risk["load_w"], 1807.1, delta=1.0)

    def test_tonight_risk_can_start_from_projected_sunset_soc(self):
        live = {"soc": 90.0, "battery_net_w": -2500.0, "load_w": 1200.0}

        with patch("growatt_guard.dashboard_insights.read_discharge_rate_history", return_value=[{"rate_w": 1700}, {"rate_w": 1700}]):
            risk = build_tonight_risk(
                live,
                battery_capacity_wh=30000,
                battery_bms_cutoff_soc=25,
                hours_to_sunrise=16,
                battery_charge_rate_w=2400,
                projection_start_soc=100,
                projection_hours=12,
                projection_basis="projected sunset SOC",
            )

        self.assertEqual(risk["level"], "watch")
        self.assertEqual(risk["projected_sunrise_soc"], 32.0)
        self.assertEqual(risk["topup_minutes"], 0.0)
        self.assertEqual(risk["projection_basis"], "projected sunset SOC")


    def _morning_payload(self, *, pv_forecast):
        status = {
            "storage_params": {
                "storageBean": {"outputConfig": "0"},
                "storageDetailBean": {
                    "bmsSoc": 44,
                    "pDischarge": 1300,
                    "pCharge": 0,
                    "ppv": 225,
                    "outPutPower": 1400,
                },
            }
        }
        schedule = {"timezone": "Africa/Lagos", "jobs": []}
        with patch("growatt_guard.dashboard_insights.read_discharge_rate_history", return_value=[{"rate_w": 400}, {"rate_w": 400}]), \
            patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), \
            patch("growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None), \
            patch("growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value=None), \
            patch("growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None), \
            patch("growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]), \
            patch("growatt_guard.dashboard_viewmodel.build_chart_data",
                  return_value={"labels": [], "soc": []}):
            return build_dashboard_data_payload(
                status,
                schedule,
                {"dates": {}},
                ThresholdDecision(50, "fixed threshold"),
                battery_capacity_wh=30000,
                battery_bms_cutoff_soc=25,
                hours_to_sunrise=22,
                battery_charge_rate_w=2100,
                hours_to_sunset=10,
                pv_forecast=pv_forecast,
                now=dt.datetime(2026, 7, 5, 8, 0),
            )

    def test_capped_solar_row_needs_a_consecutive_full_battery_run(self):
        now = dt.datetime(2026, 11, 20, 13, 23)
        live = {"soc": 99.0, "pv_w": 1360.0, "load_w": 1284.0, "grid_w": 0.0, "battery_net_w": -76.0}
        rows = [
            {"timestamp": "2026-11-20T12:53:00", "soc": 99, "pv_w": 2413, "load_w": 2322},
            {"timestamp": "2026-11-20T13:08:00", "soc": 99, "pv_w": 1268, "load_w": 1202},
            {"timestamp": "2026-11-20T13:23:00", "soc": 99, "pv_w": 1360, "load_w": 1284},
        ]

        capped = build_dashboard_recommendations(
            live, "", "charging", {"level": "comfortable"}, {},
            "1.4 kW", "Solar covering entire load", solar_capped=_capped_solar_run(rows, now),
        )
        self.assertEqual(capped[0]["title"], "Array output is capped")
        self.assertIn("full since 12:53", capped[0]["text"])
        self.assertIn("Today peaked at 2.4 kW", capped[0]["text"])

        single = build_dashboard_recommendations(
            live, "", "charging", {"level": "comfortable"}, {},
            "1.4 kW", "Solar covering entire load", solar_capped=_capped_solar_run(rows[-1:], now),
        )
        self.assertEqual(single[0]["title"], "Use solar while it is abundant")

        # PV far above load means the array is charging the battery, not capped.
        charging_rows = [
            {"timestamp": "2026-11-20T13:08:00", "soc": 99, "pv_w": 3400, "load_w": 1202},
            {"timestamp": "2026-11-20T13:23:00", "soc": 99, "pv_w": 3400, "load_w": 1284},
        ]
        charging = build_dashboard_recommendations(
            live, "", "charging", {"level": "comfortable"}, {},
            "1.4 kW", "Solar covering entire load",
            solar_capped=_capped_solar_run(charging_rows, now),
        )
        self.assertNotEqual(charging[0]["title"], "Array output is capped")

    def test_dashboard_payload_morning_projection_starts_from_the_sunset_estimate(self):
        # N21: before noon the card projects from the SOC the day's remaining PV
        # leaves at sunset, not from now-to-sunrise across a whole daylight day.
        payload = self._morning_payload(
            pv_forecast={"tomorrow_kwh": 30.0, "today_remaining_kwh": 20.0}
        )

        risk = payload["planner"]["tonight_risk"]
        outlook = payload["planner"]["outlook"]
        self.assertEqual(risk["projection_kind"], "sunset")
        self.assertGreater(risk["projection_start_soc"], 44.0)
        self.assertEqual(risk["projection_hours"], 12.0)
        self.assertIn("projected sunset SOC", outlook["sunrise_basis"])
        self.assertEqual(outlook["projected_sunset_soc"], risk["projection_start_soc"])

    def test_dashboard_payload_morning_without_a_forecast_estimates_later(self):
        payload = self._morning_payload(pv_forecast=None)

        risk = payload["planner"]["tonight_risk"]
        self.assertEqual(risk["projection_kind"], "pending")
        self.assertEqual(risk["title"], "Estimating later")
        self.assertIsNone(risk["projected_sunrise_soc"])
        self.assertIsNone(risk["topup_minutes"])
        html = build_dashboard_html(payload)
        self.assertNotIn("Top-up needed tonight", html)
        self.assertIn("waits for the day&#x27;s remaining PV", html)

    def test_tonight_risk_topup_never_exceeds_the_battery_headroom(self):
        live = {"soc": 88.0, "battery_net_w": 3000.0, "load_w": 3000.0}
        with patch("growatt_guard.dashboard_insights.read_discharge_rate_history", return_value=[{"rate_w": 3000}, {"rate_w": 3000}]):
            risk = build_tonight_risk(
                live,
                battery_capacity_wh=30000,
                battery_bms_cutoff_soc=25,
                hours_to_sunrise=22,
                battery_charge_rate_w=1000,
                hours_to_sunset=10,
                pv_remaining_kwh=6.0,
                now=dt.datetime(2026, 7, 5, 8, 0),
            )

        headroom_kwh = (100.0 - risk["projection_start_soc"]) / 100.0 * 30.0
        charged_kwh = risk["topup_minutes"] / 60.0 * 1.0
        self.assertLessEqual(charged_kwh, headroom_kwh + 1e-6)
        self.assertGreater(risk["topup_minutes"], 0.0)

    def test_dashboard_payload_includes_last_successful_pvoutput_upload(self):
        status = {
            "device": {"capacity": "50%"},
            "storage_params": {
                "storageBean": {"outputConfig": "0", "ppv": 0, "outPutPower": 500},
                "storageDetailBean": {"bmsSoc": 50, "pDischarge": 200, "pCharge": 0},
            },
        }
        schedule = {"timezone": "Africa/Lagos", "jobs": []}
        now = dt.datetime(2026, 6, 25, 8, 0)

        with patch("growatt_guard.dashboard_insights.read_discharge_rate_history", return_value=[]), patch(
            "growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None
        ), patch("growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value={}
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_pvoutput_state",
            return_value={"uploaded_at": "2026-06-25T07:55:00", "fields": {"v1": 1200}},
        ), patch("growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]), patch(
            "growatt_guard.dashboard_viewmodel.build_chart_data", return_value={"labels": [], "soc": []}
        ):
            payload = build_dashboard_data_payload(
                status, schedule, {"dates": {}}, ThresholdDecision(50, "test"), now=now
            )

        self.assertEqual(payload["freshness"]["last_successful_growatt_read_at"], "2026-06-25T08:00:00")
        self.assertEqual(payload["freshness"]["last_successful_pvoutput_upload_at"], "2026-06-25T07:55:00")

    def test_dashboard_payload_includes_automation_history_decisions_overrides_and_runtime(self):
        status = {
            "device": {"capacity": "58%"},
            "storage_params": {
                "storageBean": {"outputConfig": "0", "ppv": 0, "outPutPower": 900, "pDischarge": 760},
                "storageDetailBean": {"bmsSoc": 58},
            },
        }
        schedule = {"timezone": "Africa/Lagos", "jobs": []}
        overrides = {"dates": {"2026-06-27": {"note": "estate maintenance", "skip_all": True}}}
        audit_rows = [
            {"timestamp": "2026-06-25T06:30:00", "command": "preserve-battery", "action": "switch-to-utility"},
            {"timestamp": "2026-06-25T06:00:00", "command": "watchdog-sbu", "action": "return-sbu", "dry_run": "true"},
            {"timestamp": "2026-06-25T05:00:00", "command": "return-sbu", "action": "switch-to-sbu"},
        ]
        now = dt.datetime(2026, 6, 25, 8, 0)

        with patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None
        ), patch("growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value={}), patch(
            "growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=audit_rows
        ), patch(
            "growatt_guard.dashboard_viewmodel.build_chart_data",
            return_value={"labels": ["Wed 06-25"], "preserve": [1], "utility": [1], "watchdog": [0]},
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_utility_hold_state",
            return_value={
                "ownership": "owned",
                "target_soc": 45,
                "max_expiry": "2026-06-25T10:00:00+00:00",
            },
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_discharge_rate_history",
            return_value=[{"rate_w": 1400}, {"rate_w": 1500}],
        ):
            payload = build_dashboard_data_payload(
                status, schedule, overrides, ThresholdDecision(50, "test"),
                battery_capacity_wh=10000, battery_bms_cutoff_soc=20, now=now,
            )

        automation = payload["automation"]
        self.assertEqual(len(automation["recent_decisions"]), 2)
        self.assertEqual(automation["recent_decisions"][0]["command"], "preserve-battery")
        self.assertEqual(automation["chart_data"]["preserve"], [1])
        self.assertEqual(automation["learned_load_w"], 1450.0)
        self.assertIn("Owned Utility hold", automation["utility_hold_detail"])
        self.assertEqual(
            payload["schedule"]["upcoming_overrides"],
            [{"date": "2026-06-27", "note": "estate maintenance", "action": "skip-all"}],
        )
        self.assertEqual(payload["runtime"]["display"], "5h 00m remaining")
        self.assertEqual(payload["runtime"]["note"], "Usable to 20% floor: 3.8 kWh")

    def test_renderer_reads_no_state_or_audit_files(self):
        status = {
            "device": {"capacity": "58%"},
            "storage_params": {
                "storageBean": {"outputConfig": "0", "ppv": 0, "outPutPower": 900, "pDischarge": 760},
                "storageDetailBean": {"bmsSoc": 58},
            },
        }
        schedule = {"timezone": "Africa/Lagos", "jobs": []}
        now = dt.datetime(2026, 6, 25, 8, 0)

        with patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None
        ), patch("growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value={}), patch(
            "growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None
        ), patch("growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]), patch(
            "growatt_guard.dashboard_viewmodel.build_chart_data", return_value={"labels": [], "soc": []}
        ), patch("growatt_guard.dashboard_viewmodel.read_utility_hold_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_discharge_rate_history", return_value=[]
        ):
            payload = build_dashboard_data_payload(
                status, schedule, {"dates": {}}, ThresholdDecision(50, "test"),
                battery_capacity_wh=10000, battery_bms_cutoff_soc=20, now=now,
            )

        readers = (
            "read_pause_state", "read_battery_alert_state", "read_growatt_cloud_failure_state",
            "read_pvoutput_state", "read_mode_audit_rows", "build_chart_data",
            "read_utility_hold_state", "read_discharge_rate_history",
        )
        patches = [
            patch(f"growatt_guard.dashboard_viewmodel.{name}", side_effect=AssertionError(f"{name} read by renderer"))
            for name in readers
        ]
        for active in patches:
            active.start()
        try:
            html = build_dashboard_html(payload)
        finally:
            for active in patches:
                active.stop()

        self.assertIn("Growatt Dashboard", html)

    def test_dashboard_energy_trend_carries_every_ledger_day(self):
        status = {
            "device": {"capacity": "58%"},
            "storage_params": {
                "storageBean": {"outputConfig": "0", "ppv": 0, "outPutPower": 900, "pDischarge": 760},
                "storageDetailBean": {"bmsSoc": 58},
            },
        }
        schedule = {"timezone": "Africa/Lagos", "jobs": []}
        ledger = [
            {"date": "2026-10-31", "generated_wh": 28000, "load_wh": 21000, "utility_wh": 4000},
            {"date": "2026-11-01", "generated_wh": 31000, "load_wh": 22000, "utility_wh": 0},
            {"date": "2026-11-02", "generated_wh": 12000},
        ]
        now = dt.datetime(2026, 11, 3, 9, 0)

        with patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None
        ), patch("growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value={}), patch(
            "growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None
        ), patch("growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]), patch(
            "growatt_guard.dashboard_viewmodel.build_chart_data", return_value={"labels": [], "soc": []}
        ), patch("growatt_guard.dashboard_viewmodel.read_utility_hold_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_discharge_rate_history", return_value=[]
        ), patch("growatt_guard.dashboard_viewmodel.read_daily_generation", return_value=ledger):
            payload = build_dashboard_data_payload(
                status, schedule, {"dates": {}}, ThresholdDecision(50, "test"),
                battery_capacity_wh=10000, battery_bms_cutoff_soc=20, now=now,
            )
            html = build_dashboard_html(payload)

        months = {row["month"]: row for row in payload["energy_history"]["months"]}
        self.assertEqual(months["2026-10"]["utility_kwh"], 4.0)
        self.assertEqual(months["2026-11"]["solar_kwh"], 43.0)
        self.assertEqual(
            [row["date"] for row in payload["energy_history"]["days"]],
            ["2026-10-31", "2026-11-01", "2026-11-02"],
        )
        self.assertEqual(payload["energy_history"]["today"]["date"], "2026-11-03")
        # One Energy Trend chart replaces the month table and the month-by-day chart.
        self.assertIn('id="energy-trend-chart"', html)
        for view in ("day", "month", "year"):
            self.assertIn(f'data-trend-view="{view}"', html)
        self.assertIn('data-trend-step="-1"', html)
        self.assertIn('data-trend-summary', html)
        for stat in ("grid-share", "vs-prev", "overhead"):
            self.assertIn(f'data-trend-stat="{stat}"', html)
        self.assertIn('data-trend-verdict', html)
        self.assertNotIn("Month by Month", html)
        self.assertNotIn('id="month-energy-chart"', html)
        history = html.split('<script id="energy-history-data" type="application/json">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(history)["days"][0]["solar_kwh"], 28.0)

    def test_dashboard_topup_estimate_shows_short_topup_skip(self):
        status = {
            "storage_params": {
                "storageBean": {"outputConfig": "0"},
                "storageDetailBean": {
                    "bmsSoc": 66,
                    "pDischarge": 2402,
                    "pCharge": 0,
                },
            }
        }
        schedule = {"timezone": "Africa/Lagos", "jobs": []}

        with patch(
            "growatt_guard.dashboard_insights.read_discharge_rate_history",
            return_value=[{"rate_w": 1507}, {"rate_w": 1507}],
        ), patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value={}
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.build_chart_data",
            return_value={"labels": [], "preserve_checks": [], "utility_switches": [], "watchdog_repairs": []},
        ):
            html = render_dashboard_html(
                status,
                schedule,
                {"dates": {}},
                ThresholdDecision(50, "fixed threshold"),
                battery_capacity_wh=30000,
                battery_bms_cutoff_soc=25,
                hours_to_sunrise=8,
                battery_charge_rate_w=2400,
                auto_topup_solar_skip_min_margin_minutes=60,
                auto_topup_min_minutes=20,
                now=dt.datetime(2026, 11, 12, 19, 30),
            )

        self.assertIn("Topup to Sunrise", html)
        # The row keeps the planner's minutes and adds the skip annotation, so it
        # never contradicts the Top-up Tonight tile.
        self.assertIn("19min · skip (&lt;20min)", html)

    def test_dashboard_topup_estimate_is_not_shortened_by_the_manual_cap(self):
        status = {
            "storage_params": {
                "storageBean": {"outputConfig": "0"},
                "storageDetailBean": {
                    "bmsSoc": 20,
                    "pDischarge": 2000,
                    "pCharge": 0,
                },
            }
        }
        schedule = {"timezone": "Africa/Lagos", "jobs": []}

        def render(**overrides) -> str:
            with patch(
                "growatt_guard.dashboard_insights.read_discharge_rate_history",
                return_value=[{"rate_w": 2000}, {"rate_w": 2000}],
            ), patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), patch(
                "growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None
            ), patch(
                "growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value={}
            ), patch(
                "growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]
            ), patch(
                "growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None
            ), patch(
                "growatt_guard.dashboard_viewmodel.build_chart_data",
                return_value={"labels": [], "preserve_checks": [], "utility_switches": [], "watchdog_repairs": []},
            ):
                return render_dashboard_html(
                    status,
                    schedule,
                    {"dates": {}},
                    ThresholdDecision(50, "fixed threshold"),
                    battery_capacity_wh=30000,
                    battery_bms_cutoff_soc=25,
                    hours_to_sunrise=10,
                    battery_charge_rate_w=1000,
                    auto_topup_solar_skip_min_margin_minutes=60,
                    now=dt.datetime(2026, 11, 12, 19, 30),
                    **overrides,
                )

        # 2000 W load, 1000 W charge, no usable SOC and 11h horizon wants 7h 20m.
        # The manual /growatt_topup limit cannot shorten it: the payload never
        # carries AUTO_TOPUP_MAX_MINUTES.
        self.assertIn("7h 20m", render())

    def test_dashboard_grid_label_distinguishes_night_from_solar_cover(self):
        schedule = {"timezone": "Africa/Lagos", "jobs": []}

        def render(pv_w: int) -> str:
            status = {
                "storage_params": {
                    "storageBean": {"outputConfig": "0", "pGrid": 0, "ppv": pv_w, "outPutPower": 900,
                                    "pDischarge": 900},
                    "storageDetailBean": {"bmsSoc": 60},
                }
            }
            with patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), patch(
                "growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None
            ), patch("growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value={}), patch(
                "growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None
            ), patch("growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]), patch(
                "growatt_guard.dashboard_viewmodel.build_chart_data", return_value={"labels": []}
            ):
                return render_dashboard_html(
                    status, schedule, {"dates": {}}, ThresholdDecision(50, "test"),
                    battery_capacity_wh=10000, battery_bms_cutoff_soc=20,
                )

        self.assertIn("No meaningful grid draw", render(0))
        self.assertNotIn("Solar covering entire load", render(0))
        self.assertIn("Solar covering entire load", render(2000))

    def test_dashboard_recent_activity_hides_dry_run_rows(self):
        status = {"device": {"capacity": "90%"}, "storage_params": {"storageBean": {"outputConfig": "0"}}}
        schedule = {"timezone": "Africa/Lagos", "jobs": []}
        audit_rows = [
            {
                "timestamp": "2026-07-01T08:00:26",
                "command": "auto-topup-check",
                "action": "auto-topup-started",
                "soc": "40",
                "previous_mode": "SBU priority [0]",
                "dry_run": "true",
            },
            {
                "timestamp": "2026-07-01T08:01:04",
                "command": "watchdog-sbu",
                "action": "verified-sbu",
                "soc": "89",
                "previous_mode": "SBU priority [0]",
                "dry_run": "false",
            },
        ]

        with patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value={}
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=audit_rows
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.build_chart_data",
            return_value={"labels": [], "preserve_checks": [], "utility_switches": [], "watchdog_repairs": []},
        ):
            html = render_dashboard_html(status, schedule, {"dates": {}}, ThresholdDecision(50, "fixed threshold"))

        self.assertIn("verified-sbu", html)
        self.assertNotIn("auto-topup-started", html)

    def test_dashboard_pv_forecast_explains_missing_panel_size(self):
        status = {
            "device": {"capacity": "85%"},
            "storage_params": {
                "outputConfig": "0",
                "storageBean": {
                    "ppv": 2900,
                    "epvToday": 25.1,
                },
            },
        }
        schedule = {"timezone": "Africa/Lagos", "jobs": []}

        with patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value={}
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.build_chart_data",
            return_value={"labels": [], "preserve_checks": [], "utility_switches": [], "watchdog_repairs": []},
        ):
            html = render_dashboard_html(
                status,
                schedule,
                {"dates": {}},
                ThresholdDecision(
                    50,
                    "rainy/cloudy forecast: max cloud 90%, rain 2mm",
                    weather_category="rainy/cloudy",
                    cloud_cover=90,
                    precipitation_mm=2,
                ),
                battery_capacity_wh=30000,
                battery_bms_cutoff_soc=25,
                hours_to_sunrise=8,
                battery_charge_rate_w=2400,
                auto_topup_solar_skip_min_margin_minutes=60,
                auto_topup_min_minutes=20,
            )

        self.assertIn("Needs PANEL_KWP", html)
        self.assertIn("Set PANEL_KWP to convert Open-Meteo irradiance into PV kWh.", html)

    def test_dashboard_runtime_labels_current_load_energy_to_floor(self):
        status = {
            "device": {"capacity": "70%"},
            "storage_params": {
                "outputConfig": "0",
                "storageBean": {
                    "pDischarge": 1000,
                    "pCharge": 0,
                    "ppv": 0,
                    "outPutPower": 1000,
                },
            },
        }
        schedule = {"timezone": "Africa/Lagos", "jobs": []}

        with patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value={}
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.build_chart_data",
            return_value={"labels": [], "preserve_checks": [], "utility_switches": [], "watchdog_repairs": []},
        ):
            html = render_dashboard_html(
                status,
                schedule,
                {"dates": {}},
                ThresholdDecision(50, "fixed threshold"),
                battery_capacity_wh=30000,
                battery_bms_cutoff_soc=25,
            )

        self.assertIn('id="tile-battery"', html)
        self.assertIn("13h 30m remaining", html)
        self.assertIn("Usable to 25% floor: 13.5 kWh", html)
        self.assertNotIn("Capacity 30.0 kWh", html)

    def test_dashboard_runtime_handles_near_zero_battery_draw(self):
        status = {
            "device": {"capacity": "98%"},
            "storage_params": {
                "outputConfig": "0",
                "storageBean": {
                    "pDischarge": 53,
                    "pCharge": 0,
                    "ppv": 1134,
                    "outPutPower": 1088,
                },
            },
        }
        schedule = {"timezone": "Africa/Lagos", "jobs": []}

        with patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value={}
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.build_chart_data",
            return_value={"labels": [], "preserve_checks": [], "utility_switches": [], "watchdog_repairs": []},
        ):
            html = render_dashboard_html(
                status,
                schedule,
                {"dates": {}},
                ThresholdDecision(50, "fixed threshold"),
                battery_capacity_wh=30000,
                battery_bms_cutoff_soc=25,
            )

        self.assertIn("PV covering load", html)
        self.assertIn("Live battery draw only 53 W", html)
        self.assertNotIn("413h", html)

    def test_dashboard_pv_forecast_shows_rain_adjusted_headline(self):
        status = {
            "device": {"capacity": "85%"},
            "storage_params": {
                "outputConfig": "0",
                "storageBean": {
                    "ppv": 2900,
                    "epvToday": 25.1,
                },
            },
        }
        schedule = {"timezone": "Africa/Lagos", "jobs": []}

        with patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value={}
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.build_chart_data",
            return_value={"labels": [], "preserve_checks": [], "utility_switches": [], "watchdog_repairs": []},
        ):
            html = render_dashboard_html(
                status,
                schedule,
                {"dates": {}},
                ThresholdDecision(
                    50,
                    "rainy/cloudy forecast: max cloud 90%, rain 2mm",
                    weather_category="rainy/cloudy",
                    cloud_cover=90,
                    precipitation_mm=2,
                ),
                pv_forecast={
                    "tomorrow_kwh": 18.3,
                    "base_tomorrow_kwh": 30.5,
                    "today_remaining_kwh": 8.2,
                    "panel_kwp": 6.0,
                    "weather_adjusted": True,
                    "weather_adjustment_factor": 0.6,
                    "weather_adjustment_source": "conservative default",
                    "tomorrow_cloud_cover": 90,
                    "tomorrow_precipitation_mm": 2,
                },
            )

        self.assertIn("Tomorrow PV", html)
        self.assertIn("18.3 kWh", html)
        self.assertIn("Rain-adjusted", html)
        self.assertIn("Rain-adjusted from 30.5 kWh", html)
        self.assertIn("60% conservative default factor", html)

    def test_dashboard_labels_sunny_calibrated_forecast(self):
        status = {
            "device": {"capacity": "85%"},
            "storage_params": {
                "outputConfig": "0",
                "storageBean": {
                    "ppv": 2900,
                    "epvToday": 25.1,
                },
            },
        }
        schedule = {"timezone": "Africa/Lagos", "jobs": []}

        with patch("growatt_guard.dashboard_viewmodel.read_pause_state", return_value=None), patch(
            "growatt_guard.dashboard_viewmodel.read_battery_alert_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_growatt_cloud_failure_state", return_value={}
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_mode_audit_rows", return_value=[]
        ), patch(
            "growatt_guard.dashboard_viewmodel.read_pvoutput_state", return_value=None
        ), patch(
            "growatt_guard.dashboard_viewmodel.build_chart_data",
            return_value={"labels": [], "preserve_checks": [], "utility_switches": [], "watchdog_repairs": []},
        ):
            html = render_dashboard_html(
                status,
                schedule,
                {"dates": {}},
                ThresholdDecision(
                    30,
                    "sunny forecast: max cloud 7%, rain 0.2mm",
                    weather_category="sunny",
                    cloud_cover=7,
                    precipitation_mm=0.2,
                ),
                pv_forecast={
                    "tomorrow_kwh": 23.0,
                    "base_tomorrow_kwh": 30.3,
                    "today_remaining_kwh": 7.6,
                    "base_today_remaining_kwh": 10.0,
                    "panel_kwp": 9.5,
                    "weather_adjusted": True,
                    "weather_adjustment_factor": 0.76,
                    "weather_adjustment_source": "learned from recent sunny days",
                    "tomorrow_weather_category": "sunny",
                    "tomorrow_cloud_cover": 7,
                    "tomorrow_precipitation_mm": 0.2,
                    "today_weather_adjusted": True,
                    "today_weather_adjustment_factor": 0.76,
                    "today_weather_adjustment_source": "learned from recent sunny days",
                    "today_weather_category": "sunny",
                },
            )

        self.assertIn("Tomorrow PV", html)
        self.assertIn("23.0 kWh", html)
        self.assertIn("Sunny-calibrated", html)
        self.assertIn("Sunny-calibrated from 30.3 kWh", html)
        self.assertIn("Sunny-calibrated from 10.0 kWh (76%)", html)
        self.assertIn("76% learned from recent sunny days factor", html)

    def test_dashboard_asset_for_path_handles_missing_json(self):
        with TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "dashboard.html"
            output.write_text("<html>ok</html>", encoding="utf-8")

            asset = dashboard_asset_for_path(output, "/dashboard.json")

        self.assertIsNotNone(asset)
        self.assertEqual(asset[0], 503)
        self.assertEqual(asset[1], "application/json; charset=utf-8")
        self.assertEqual(json.loads(asset[2])["error"], "dashboard_json_not_generated")
        self.assertIsNone(dashboard_asset_for_path(output, "/not-found"))

    def test_dashboard_asset_for_path_serves_install_assets(self):
        with TemporaryDirectory() as tmpdir:
            output = Path(tmpdir) / "dashboard.html"
            manifest_asset = dashboard_asset_for_path(output, "/manifest.webmanifest?version=1")
            svg_asset = dashboard_asset_for_path(output, "/dashboard-icon.svg")
            icon_assets = {
                size: dashboard_asset_for_path(output, f"/dashboard-icon-{size}.png")
                for size in (180, 192, 512)
            }
            maskable_asset = dashboard_asset_for_path(output, "/dashboard-icon-maskable-512.png")

        self.assertEqual(manifest_asset[0:2], (200, "application/manifest+json; charset=utf-8"))
        manifest = json.loads(manifest_asset[2])
        self.assertEqual(manifest["id"], "/dashboard.html")
        self.assertEqual(manifest["start_url"], "/dashboard.html")
        self.assertEqual(manifest["display"], "standalone")
        self.assertEqual({icon["sizes"] for icon in manifest["icons"]}, {"192x192", "512x512"})
        self.assertTrue(any(icon["purpose"] == "maskable" for icon in manifest["icons"]))
        self.assertEqual(svg_asset[0:2], (200, "image/svg+xml; charset=utf-8"))
        self.assertIn(b"Growatt energy dashboard", svg_asset[2])
        for size, asset in icon_assets.items():
            self.assertEqual(asset[0:2], (200, "image/png"))
            self.assertEqual(int.from_bytes(asset[2][16:20]), size)
            self.assertEqual(int.from_bytes(asset[2][20:24]), size)
        self.assertEqual(maskable_asset[0:2], (200, "image/png"))
        self.assertEqual(int.from_bytes(maskable_asset[2][16:20]), 512)

class TodayJobRowsTests(unittest.TestCase):
    SCHEDULE = {
        "jobs": [
            {"id": "morning-preserve", "cron": "30 6 * * *", "command": "preserve-battery"},
            {"id": "morning-health", "cron": "10 6 * * *", "command": "health-check", "args": ["--notify"]},
            {"id": "watchdog", "cron": "*/30 * * * *", "command": "watchdog-sbu"},
        ],
    }

    def test_all_ok_with_no_overrides(self):
        today = dt.date(2026, 6, 20)
        rows = _today_job_rows(self.SCHEDULE, {}, today)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(st == "OK" for _, _, _, st in rows))

    def test_skip_all_marks_jobs_as_skip(self):
        today = dt.date(2026, 6, 20)
        rows = _today_job_rows(self.SCHEDULE, {"skip_all": True}, today)
        self.assertTrue(all(st == "SKIP" for _, _, _, st in rows))

    def test_individual_skip_marks_one_job(self):
        today = dt.date(2026, 6, 20)
        rows = _today_job_rows(self.SCHEDULE, {"skip": ["morning-preserve"]}, today)
        statuses = {jid: st for _, jid, _, st in rows}
        self.assertEqual(statuses["morning-preserve"], "SKIP")
        self.assertEqual(statuses["morning-health"], "OK")

    def test_replace_shows_replacement_command(self):
        today = dt.date(2026, 6, 20)
        override = {"replace": {"morning-preserve": {"command": "health-check", "args": ["--notify"]}}}
        rows = _today_job_rows(self.SCHEDULE, override, today)
        statuses = {jid: st for _, jid, _, st in rows}
        self.assertIn("health-check", statuses["morning-preserve"])

    def test_interval_job_shows_every_n_min_label(self):
        today = dt.date(2026, 6, 20)
        rows = _today_job_rows(self.SCHEDULE, {}, today)
        time_strs = {jid: t for t, jid, _, _ in rows}
        self.assertIn("every", time_strs["watchdog"])


class ChartDataTests(unittest.TestCase):
    def test_chart_data_has_correct_keys(self):
        with TemporaryDirectory() as tmpdir, patch("growatt_guard.audit.MODE_AUDIT_FILE", Path(tmpdir) / "m.csv"):
            data = build_chart_data(dt.datetime(2026, 6, 20, 12, 0), days=7)
        self.assertIn("labels", data)
        self.assertIn("preserve_checks", data)
        self.assertIn("utility_switches", data)
        self.assertIn("watchdog_repairs", data)
        self.assertEqual(len(data["labels"]), 7)

    def test_chart_data_counts_correct_events(self):
        with TemporaryDirectory() as tmpdir:
            audit_path = Path(tmpdir) / "m.csv"
            audit_path.write_text(
                "\n".join([
                    "timestamp,command,soc,threshold,weather_category,previous_mode,action,dry_run,result,note",
                    "2026-06-19T06:30:00,preserve-battery,47,50,normal,SBU priority [0],switch-to-utility,false,ok,",
                    "2026-06-19T06:30:00,preserve-battery,55,50,normal,SBU priority [0],no-change,false,skipped,",
                    "2026-06-20T08:00:00,watchdog-sbu,54,,normal,Utility first [2],repair-sbu,false,ok,",
                ]),
                encoding="utf-8",
            )
            with patch("growatt_guard.audit.MODE_AUDIT_FILE", audit_path):
                data = build_chart_data(dt.datetime(2026, 6, 20, 12, 0), days=7)

        labels = data["labels"]
        label_19 = dt.date(2026, 6, 19).strftime("%a %m-%d")
        label_20 = dt.date(2026, 6, 20).strftime("%a %m-%d")
        idx_19 = labels.index(label_19)
        idx_20 = labels.index(label_20)
        self.assertEqual(data["preserve_checks"][idx_19], 2)
        self.assertEqual(data["utility_switches"][idx_19], 1)
        self.assertEqual(data["watchdog_repairs"][idx_20], 1)


class UpcomingOverrideRowsTests(unittest.TestCase):
    def test_empty_when_no_overrides(self):
        today = dt.date(2026, 6, 20)
        rows = _upcoming_override_rows({}, today)
        self.assertEqual(rows, [])

    def test_excludes_today_and_past(self):
        today = dt.date(2026, 6, 20)
        overrides = {
            "dates": {
                "2026-06-19": {"skip_all": True},
                "2026-06-20": {"skip_all": True},
                "2026-06-21": {"skip_all": True},
            }
        }
        rows = _upcoming_override_rows(overrides, today)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], "2026-06-21")

    def test_skip_all_shows_correct_action(self):
        today = dt.date(2026, 6, 20)
        overrides = {"dates": {"2026-06-21": {"skip_all": True, "note": "Holiday"}}}
        rows = _upcoming_override_rows(overrides, today)
        date_str, note, action = rows[0]
        self.assertEqual(action, "skip-all")
        self.assertEqual(note, "Holiday")


if __name__ == "__main__":
    unittest.main()
