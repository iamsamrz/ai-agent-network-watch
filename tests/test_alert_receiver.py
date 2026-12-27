import unittest

from observability.receiver import Notifications


class ReceiverTests(unittest.TestCase):
    def test_retries_and_late_repeats_do_not_duplicate_episode(self):
        notifications = Notifications()
        firing = {
            "fingerprint": "a1b2c3",
            "startsAt": "2026-01-01T00:00:00Z",
            "status": "firing",
            "labels": {"alertname": "CollectorAppStale", "app": "inventory-app"},
        }
        resolved = dict(firing, status="resolved")
        new_episode = dict(firing, startsAt="2026-01-01T01:00:00Z")
        for alert in (firing, firing, resolved, resolved, firing, new_episode):
            notifications.receive({"alerts": [alert]})
        rows = notifications.snapshot()
        self.assertEqual([row["status"] for row in rows], ["firing", "resolved", "firing"])
        self.assertEqual(rows[0]["starts_at"], rows[1]["starts_at"])
        self.assertNotEqual(rows[1]["starts_at"], rows[2]["starts_at"])
