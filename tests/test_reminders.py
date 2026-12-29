from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from http.server import HTTPServer
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from examples.check_staging_handoff import StagingReceiver
from network_watch_dashboard import DashboardHandler
from network_watch_dashboard.collector import Collector
from network_watch_dashboard.reminders import RecurrenceReminders


class ReminderTests(unittest.TestCase):
    def test_deadline_cancellation_and_restart_with_lost_acknowledgement(self):
        policy = {"inventory-staging": {"tools": [], "egress_hosts": [], "heartbeat_seconds": 120}}
        token = "s" * 32
        with TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), StagingReceiver) as receiver:
            database = Path(tmp) / "incidents.db"
            receiver.token = token
            receiver.available = True
            receiver.lose_ack = False
            receiver.notifications = {}
            worker = Thread(target=receiver.serve_forever)
            worker.start()
            try:
                collector = Collector(database, policy, {"inventory-staging": token})
                base = dict(version=1, app="inventory-staging", event_id="initial",
                            request_id="request", kind="tool_call", target="inventory.export", outcome="blocked")
                collector.record(base)
                collector.record(dict(base, event_id="evidence"))
                collector.acknowledge(1, "reviewer")
                collector.resolve(1, "reviewer", "Keep export outside the allowlist.", 2)
                pending = dict(base, event_id="pending")
                incident, _ = collector.record(pending)
                cancelled, _ = collector.record(dict(base, event_id="cancelled"))
                collector.acknowledge(cancelled["id"], "reviewer")
                deadline = datetime.fromisoformat(incident["received_at"]) + timedelta(minutes=5)
                url = "http://127.0.0.1:8765"
                reminders = RecurrenceReminders(collector, receiver.server_port, token, url, "reviewer")
                def request(path, *, signed_in=True, post=False, private=True):
                    with HTTPServer(("127.0.0.1", 0), DashboardHandler) as dashboard:
                        dashboard.collector = collector
                        dashboard.reminders = reminders
                        dashboard.dashboard_username = "reviewer"
                        dashboard.dashboard_authorization = b"Basic dGVzdDp0ZXN0" if private else None
                        headers = {"Authorization": "Basic dGVzdDp0ZXN0"} if signed_in else {}
                        if post:
                            headers["Origin"] = f"http://127.0.0.1:{dashboard.server_port}"
                        with closing(HTTPConnection("127.0.0.1", dashboard.server_port, timeout=2)) as client:
                            client.request("POST" if post else "GET", path, headers=headers)
                            dashboard.handle_request()
                            response = client.getresponse()
                            return response.status, response.read()

                def history():
                    status, body = request("/api/collector/timeline")
                    self.assertEqual(status, 200)
                    return {event["event_id"]: event.get("reminder")
                            for event in json.loads(body)["events"]}

                self.assertFalse(collector.record(pending)[1])
                reminders.flush(deadline - timedelta(microseconds=1))
                self.assertEqual(receiver.notifications, {})
                report = history()
                self.assertEqual(report["pending"], {
                    "state": "Waiting", "deadline": deadline.isoformat(), "last_attempt": None,
                })
                self.assertEqual(report["cancelled"]["state"], "Cancelled")
                self.assertIsNone(report["cancelled"]["last_attempt"])
                self.assertIsNone(report["initial"])
                receiver.available = False
                reminders.flush(deadline)
                self.assertEqual(receiver.notifications, {})
                self.assertEqual(history()["pending"], {
                    "state": "Retrying", "deadline": deadline.isoformat(), "last_attempt": deadline.isoformat(),
                })

                receiver.available = True
                receiver.lose_ack = True
                reminders.flush(deadline + timedelta(seconds=1))
                self.assertEqual(history()["pending"]["state"], "Retrying")
                (notification,) = receiver.notifications.values()
                self.assertEqual(notification["tool"], "inventory.export")
                self.assertEqual(notification["reviewer"], "reviewer")
                self.assertEqual(notification["incident_url"], url + "/incidents/3#collector")
                self.assertEqual(notification["report_url"], url + "/api/collector/incidents/3.json")
                self.assertEqual(notification["evidence_url"], url + "/api/collector/incidents/2.json")
                self.assertEqual(notification["prior_decision"], "Keep export outside the allowlist.")

                collector = Collector(database, policy, {"inventory-staging": token})
                reminders = RecurrenceReminders(collector, receiver.server_port, token, url, "reviewer")
                receiver.lose_ack = False
                recovery = deadline + timedelta(seconds=2)
                reminders.flush(recovery)
                self.assertEqual(history()["pending"], {
                    "state": "Delivered", "deadline": deadline.isoformat(), "last_attempt": recovery.isoformat(),
                })
                self.assertEqual(history()["cancelled"]["state"], "Cancelled")
                self.assertFalse(collector.record(pending)[1])
                restarted = RecurrenceReminders(
                    Collector(database, policy, {"inventory-staging": token}), receiver.server_port,
                    token, url, "reviewer",
                )
                with patch.object(restarted, "deliver") as deliver:
                    restarted.flush(deadline + timedelta(minutes=1))
                    deliver.assert_not_called()
                self.assertEqual(list(receiver.notifications.values()), [notification])
                with closing(collector.connect()) as db:
                    self.assertEqual([row[0] for row in db.execute(
                        "SELECT incident_id FROM recurrence_reminder_delivery"
                    )], [incident["id"]])
                for index in range(101):
                    collector.record(dict(base, event_id=f"later-{index}", target="inventory.read"))
                self.assertNotIn("pending", history())
                page_path = "/incidents/3"
                api_path = "/api/collector/incidents/3"
                for path in (page_path, api_path):
                    self.assertEqual(request(path, signed_in=False)[0], 401)
                    self.assertEqual(request(path, private=False)[0], 404)
                self.assertIn(b"Collector timeline", request(page_path)[1])
                (alert,) = json.loads(request(api_path)[1])["events"]
                self.assertEqual(alert["id"], 3)
                self.assertEqual(alert["prior_incident_id"], 1)
                self.assertEqual(alert["prior_evidence_id"], 2)
                self.assertEqual(alert["reminder"]["state"], "Delivered")
                self.assertIsNone(alert["acknowledged_at"])
                self.assertEqual(request(api_path + "/acknowledge", post=True)[0], 200)
                (updated,) = json.loads(request(api_path)[1])["events"]
                self.assertEqual(updated["acknowledged_by"], "reviewer")
                self.assertEqual(updated["reminder"], alert["reminder"])
                (original,) = json.loads(request("/api/collector/incidents/1")[1])["events"]
                self.assertIsNotNone(original["resolved_at"])
            finally:
                receiver.shutdown()
                worker.join()
