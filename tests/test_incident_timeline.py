import unittest

from network_watch_dashboard.incident_timeline import build_timeline


class IncidentTimelineTests(unittest.TestCase):
    def test_unconfirmed_with_matching_evidence_only(self):
        review = dict(advisory_id="GHSA-example", ecosystem="pip", package="sample",
                      reviewed_at="2026-01-15T09:00:00Z", service="inventory-app", pull_request="#42")
        advisory = dict(ghsa_id="GHSA-example", vulnerabilities=[
            {"package": {"ecosystem": "pip", "name": "sample"}, "vulnerable_version_range": "< 2"},
        ])
        event = dict(id=1, finding="EGRESS_OUTSIDE_POLICY", app="inventory-app", outcome="blocked",
                     target="export.example", sent_at=None, received_at="2026-01-15T09:12:00Z")

        report = build_timeline(review, advisory, {"incident": event}, 1)
        self.assertEqual(report["relationship"], "unconfirmed")
        self.assertEqual([item["kind"] for item in report["timeline"]],
                         ["dependency_advisory", "runtime_alert"])
        for changes, message in [
            ({"id": 2}, "requested alert"),
            ({"finding": None}, "requested alert"),
            ({"app": "other-app"}, "same service"),
            ({"sent_at": "2026-01-15T08:59:00Z"}, "within 24 hours"),
            ({"sent_at": "2026-01-16T09:01:00Z"}, "within 24 hours"),
        ]:
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, message):
                build_timeline(review, advisory, {"incident": dict(event, **changes)}, 1)

        with self.assertRaisesRegex(ValueError, "ecosystem and package"):
            build_timeline(dict(review, package="unrelated"), advisory, {"incident": event}, 1)
        with self.assertRaisesRegex(ValueError, "active advisory"):
            build_timeline(review, dict(advisory, withdrawn_at="2026-01-14"), {"incident": event}, 1)
