import http.client
import json
import socketserver
import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from growatt_guard.dashboard_control import build_control_state, execute_control_action
from growatt_guard.dashboard_service import make_dashboard_handler


class DashboardControlTests(unittest.TestCase):
    def _dummy_config(self):
        return SimpleNamespace(
            discord_topup_max_minutes=180,
            battery_capacity_wh=30000.0,
            battery_charge_rate_w=1950.0,
        )

    def test_mute_and_unmute_alerts_update_local_state(self):
        with TemporaryDirectory() as tmpdir:
            bat_mute = Path(tmpdir) / "battery_mute.json"
            waste_mute = Path(tmpdir) / "waste_mute.json"
            with patch("growatt_guard.state.BATTERY_ALERT_MUTED_FILE", bat_mute), patch(
                "growatt_guard.state.WASTE_ALERT_FILE", waste_mute
            ), patch("growatt_guard.dashboard_control.read_pause_state", return_value=None), patch(
                "growatt_guard.dashboard_control.read_outage_days_state", return_value=None
            ), patch("growatt_guard.dashboard_control.read_topup_state", return_value=None), patch(
                "growatt_guard.dashboard_control.read_utility_hold_state", return_value=None
            ), patch("growatt_guard.dashboard_control.topup_is_active", return_value=False), patch(
                "growatt_guard.dashboard_control.utility_hold_ownership", return_value=None
            ), patch("growatt_guard.dashboard_control.waste_alert_is_snoozed", return_value=False):
                code, payload = execute_control_action({"action": ["mute_alert"], "target": ["both"]})
                self.assertEqual(code, 200)
                self.assertTrue(payload["ok"])
                self.assertTrue(payload["state"]["battery_alert_muted"])
                self.assertTrue(payload["state"]["waste_alert_muted"])

                code, payload = execute_control_action({"action": ["unmute_alert"], "target": ["battery"]})
                self.assertEqual(code, 200)
                self.assertFalse(payload["state"]["battery_alert_muted"])
                self.assertTrue(payload["state"]["waste_alert_muted"])

    def test_allowlisted_cli_actions_route_exact_tokens(self):
        cases = [
            ({"action": ["refresh"]}, ["observability-refresh"], True),
            ({"action": ["pause"], "hours": ["72"], "reason": ["Away"]}, ["pause", "--hours", "72", "--reason", "Away"], False),
            ({"action": ["resume"]}, ["resume"], False),
            ({"action": ["outage_days"], "mode": ["weekdays"]}, ["set-outage-days", "weekdays", "--reason", "Dashboard control"], False),
            ({"action": ["sbu"]}, ["return-sbu"], True),
            ({"action": ["utility"], "reason": ["Test"]}, ["force-utility", "--reason", "Test"], True),
            ({"action": ["preserve"]}, ["preserve-battery"], True),
            ({"action": ["adopt_utility"], "target_soc": ["80"]}, ["adopt-utility", "80"], True),
            ({"action": ["snooze_waste"], "duration": ["2h"]}, ["snooze-waste", "2h"], False),
        ]
        for form, expected_tokens, expected_reload in cases:
            with patch("growatt_guard.dashboard_control.run_guard_cli", return_value=(0, "OK")) as mock_cli, patch(
                "growatt_guard.dashboard_control.build_control_state", return_value={"paused": False}
            ):
                code, payload = execute_control_action(form, self._dummy_config())
                self.assertEqual(code, 200, form)
                self.assertTrue(payload["ok"])
                self.assertEqual(payload["reload"], expected_reload)
                mock_cli.assert_called_once()
                self.assertEqual(mock_cli.call_args[0][0], expected_tokens)

    def test_validation_rejects_bad_inputs(self):
        bad_forms = [
            {"action": ["unknown_cmd"]},
            {"action": ["pause"], "hours": ["0"]},
            {"action": ["pause"], "hours": ["999"]},
            {"action": ["outage_days"], "mode": ["sundays"]},
            {"action": ["adopt_utility"], "target_soc": ["105"]},
            {"action": ["snooze_waste"], "duration": ["99d"]},
            {"action": ["mute_alert"], "target": ["invalid"]},
            {"action": ["topup_start"], "minutes": ["60"], "target_soc": ["80"]},
            {"action": ["topup_start"]},
        ]
        with patch("growatt_guard.dashboard_control.build_control_state", return_value={}):
            for form in bad_forms:
                code, payload = execute_control_action(form, self._dummy_config())
                self.assertEqual(code, 400, form)
                self.assertFalse(payload["ok"])

    def test_topup_start_by_minutes_and_cancel(self):
        with patch("growatt_guard.dashboard_control.topup_is_active", return_value=False), patch(
            "growatt_guard.dashboard_control.utility_hold_ownership", return_value=None
        ), patch("growatt_guard.dashboard_control.write_utility_hold_state") as mock_write_hold, patch(
            "growatt_guard.dashboard_control.run_guard_cli", side_effect=[(0, "paused"), (0, "utility ok")]
        ) as mock_cli, patch("growatt_guard.dashboard_control.build_control_state", return_value={"topup_active": True}):
            code, payload = execute_control_action({"action": ["topup_start"], "minutes": ["45"]}, self._dummy_config())
            self.assertEqual(code, 200)
            self.assertTrue(payload["ok"])
            self.assertTrue(payload["reload"])
            mock_write_hold.assert_called_once()
            self.assertEqual(mock_cli.call_count, 2)
            self.assertEqual(mock_cli.call_args_list[0][0][0][0], "pause")
            self.assertEqual(mock_cli.call_args_list[1][0][0][0], "force-utility")

        with patch("growatt_guard.dashboard_control.topup_is_active", return_value=True), patch(
            "growatt_guard.dashboard_control.run_guard_cli", side_effect=[(0, "resumed"), (0, "sbu ok")]
        ), patch("growatt_guard.dashboard_control.finalize_topup_state_after_sbu", return_value=True), patch(
            "growatt_guard.dashboard_control.build_control_state", return_value={"topup_active": False}
        ):
            code, payload = execute_control_action({"action": ["topup_cancel"]}, self._dummy_config())
            self.assertEqual(code, 200)
            self.assertTrue(payload["ok"])
            self.assertTrue(payload["reload"])

    def test_topup_start_by_target_soc(self):
        with patch("growatt_guard.dashboard_control.topup_is_active", return_value=False), patch(
            "growatt_guard.dashboard_control.utility_hold_ownership", return_value=None
        ), patch("growatt_guard.dashboard_control.write_utility_hold_state") as mock_write_hold, patch(
            "growatt_guard.dashboard_control.run_guard_cli",
            side_effect=[
                (0, "soc=50% output=SBU"),
                (0, "paused"),
                (0, "utility ok"),
            ],
        ), patch("growatt_guard.dashboard_control.build_control_state", return_value={"topup_active": True}):
            code, payload = execute_control_action({"action": ["topup_start"], "target_soc": ["60"]}, self._dummy_config())
            self.assertEqual(code, 200)
            self.assertTrue(payload["ok"])
            self.assertIn("50% -> 60%", payload["message"])
            self.assertEqual(mock_write_hold.call_args.kwargs["target_soc"], 60.0)
            self.assertEqual(mock_write_hold.call_args.kwargs["completion_policy"], "soc")

    def test_http_api_control_get_post_and_csrf_protection(self):
        with TemporaryDirectory() as tmpdir:
            html_path = Path(tmpdir) / "dashboard.html"
            html_path.write_text("<html>ok</html>", encoding="utf-8")
            handler_cls = make_dashboard_handler(html_path, config=self._dummy_config())
            server = socketserver.TCPServer(("127.0.0.1", 0), handler_cls)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch("growatt_guard.dashboard_service.build_control_state", return_value={"paused": False, "topup_active": False}):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    conn.request("GET", "/api/control")
                    resp = conn.getresponse()
                    self.assertEqual(resp.status, 200)
                    data = json.loads(resp.read().decode("utf-8"))
                    self.assertFalse(data["paused"])
                    conn.close()

                # Cross-origin POST rejected
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request(
                    "POST",
                    "/api/control",
                    body="action=resume",
                    headers={
                        "Host": f"127.0.0.1:{port}",
                        "Origin": "https://evil.example",
                        "Content-Type": "application/x-www-form-urlencoded",
                    },
                )
                resp = conn.getresponse()
                self.assertEqual(resp.status, 403)
                resp.read()
                conn.close()

                # Same-origin POST succeeds
                with patch(
                    "growatt_guard.dashboard_service.execute_control_action",
                    return_value=(200, {"ok": True, "action": "resume", "message": "Resumed.", "state": {"paused": False}}),
                ):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    conn.request(
                        "POST",
                        "/api/control",
                        body="action=resume",
                        headers={
                            "Host": f"127.0.0.1:{port}",
                            "Origin": f"http://127.0.0.1:{port}",
                            "Content-Type": "application/x-www-form-urlencoded",
                        },
                    )
                    resp = conn.getresponse()
                    self.assertEqual(resp.status, 200)
                    body = json.loads(resp.read().decode("utf-8"))
                    self.assertTrue(body["ok"])
                    self.assertEqual(body["action"], "resume")
                    conn.close()
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
