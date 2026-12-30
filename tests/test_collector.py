from contextlib import closing
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.parse import urlencode
from unittest.mock import patch

from ai_agent_network_watch import read_policy
from network_watch_dashboard import DashboardHandler, main
from network_watch_dashboard.collector import Collector

POLICY = Path(__file__).resolve().parents[1] / "examples" / "collector-policy.json"
TOKENS = {"inventory-app": "a" * 32, "change-review-app": "b" * 32}
EVENTS = "/api/collector/events"


class CollectorTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.database = Path(tmp.name) / "history.sqlite3"
        self.policy = read_policy(POLICY)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), DashboardHandler)
        self.addCleanup(self.server.server_close)
        self.server.collector = Collector(self.database, self.policy, TOKENS)
        worker = Thread(target=self.server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 5)
        self.addCleanup(self.server.shutdown)
        self.event = dict(version=1, app="inventory-app", event_id="e1", request_id="r1",
                          kind="tool_call", target="inventory.read", outcome="allowed")

    def request(self, path, *, body=None, headers=None):
        method = "GET" if body is None else "POST"
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as client:
            client.request(method, path, body, headers or {})
            response = client.getresponse()
            return response.status, response.read()

    def post(self, event, **headers):
        return self.request(EVENTS, body=json.dumps(event), headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {TOKENS['inventory-app']}",
            **headers,
        })

    def test_event_lifecycle_and_request_exports_survive_reopen(self):
        self.assertEqual(self.post(self.event)[0], 201)
        self.assertEqual(self.post(self.event)[0], 200)
        self.assertEqual(self.post(dict(self.event, target="other"))[0], 422)
        blocked = dict(self.event, event_id="e2", kind="egress",
                       target="unexpected.invalid", outcome="blocked")
        status, payload = self.post(blocked)
        self.assertEqual(status, 201)
        incident_id = json.loads(payload)["id"]
        other_app = dict(self.event, app="change-review-app", target="change.review")
        self.assertEqual(self.post(other_app, Authorization=f"Bearer {TOKENS['change-review-app']}")[0], 201)

        export = f"/api/collector/incidents/{incident_id}"
        before = [self.request(export + suffix) for suffix in (".md", ".json")]
        self.server.collector = Collector(self.database, self.policy, TOKENS)
        self.assertEqual([self.request(export + suffix) for suffix in (".md", ".json")], before)
        timeline = json.loads(self.request("/api/collector/timeline")[1])["events"]
        self.assertEqual([event["finding"] for event in timeline], [None, "EGRESS_OUTSIDE_POLICY", None])
        self.assertEqual([event["event_id"] for event in json.loads(before[1][1])["timeline"]], ["e1", "e2"])
        self.assertIn(b"unexpected.invalid", before[0][1])
        self.assertEqual(self.request("/api/collector/incidents/1.json")[0], 404)

    def test_outside_tool_explains_incident_in_both_exports(self):
        status, body = self.post(dict(self.event, target="inventory.export", outcome="blocked"))
        self.assertEqual(status, 201)
        export = "/api/collector/incidents/" + str(json.loads(body)["id"])
        status, payload = self.request(export + ".json")
        self.assertEqual(status, 200)
        report = json.loads(payload)
        self.assertEqual(report["incident"]["finding"], "TOOL_OUTSIDE_POLICY")
        self.assertIn("inventory.export is outside the tool allowlist", report["reason"])
        self.assertIn("Ask the app owner", report["next_step"])
        status, markdown = self.request(export + ".md")
        self.assertEqual(status, 200)
        for key in ("reason", "next_step"):
            self.assertIn(report[key].encode(), markdown)

    def test_acknowledgement_is_private_and_survives_reopen_and_replay(self):
        event = dict(self.event, target="inventory.export", outcome="blocked")
        self.assertEqual(self.post(event)[0], 201)
        path = "/api/collector/incidents/1/acknowledge"
        auth = {"Authorization": "Basic dGVzdDp0ZXN0"}
        self.assertEqual(self.request(path, body=b"")[0], 404)
        self.server.dashboard_authorization = auth["Authorization"].encode()
        self.server.dashboard_username = "staging-reviewer"
        self.assertEqual(self.request(path, body=b"")[0], 401)
        self.assertEqual(self.request(path, body=b"", headers=auth)[0], 403)
        headers = {**auth, "Origin": f"http://127.0.0.1:{self.server.server_port}"}
        self.assertEqual(self.request(path, body=b"forged actor", headers=headers)[0], 400)
        self.assertEqual(self.request(path.replace("/1/", "/2/"), body=b"", headers=headers)[0], 404)
        with patch.object(self.server.collector, "acknowledge", side_effect=sqlite3.OperationalError):
            self.assertEqual(self.request(path, body=b"", headers=headers)[0], 503)

        start = datetime.now(timezone.utc)
        status, body = self.request(path, body=b"", headers=headers)
        end = datetime.now(timezone.utc)
        self.assertEqual(status, 200)
        recorded = json.loads(body)
        self.assertEqual(recorded["acknowledged_by"], "staging-reviewer")
        self.assertLessEqual(start, datetime.fromisoformat(recorded["acknowledged_at"]))
        self.assertLessEqual(datetime.fromisoformat(recorded["acknowledged_at"]), end)

        self.server.collector = Collector(self.database, self.policy, TOKENS)
        self.assertEqual(self.post(event)[0], 200)
        self.assertEqual(json.loads(self.request(path, body=b"", headers=headers)[1]), recorded)
        timeline = "/api/collector/timeline"
        (stored,) = json.loads(self.request(timeline, headers=auth)[1])["events"]
        self.assertEqual({key: stored[key] for key in recorded}, recorded)
        self.server.dashboard_authorization = None
        (public,) = json.loads(self.request(timeline)[1])["events"]
        self.assertNotIn("acknowledged_by", public)
        self.server.collector.prune(end + timedelta(days=31))
        self.assertIsNone(self.server.collector.acknowledge(1, "staging-reviewer"))

    def test_resolution_evidence_survives_replay_and_fresh_attempt_opens(self):
        event = dict(self.event, target="inventory.export", outcome="blocked")
        self.assertEqual(self.post(event)[0], 201)
        self.assertEqual(self.post(dict(event, event_id="unrelated", target="other"))[0], 201)
        self.assertEqual(self.post(dict(event, event_id="verification"))[0], 201)
        path = "/api/collector/incidents/1/resolve"
        auth = {"Authorization": "Basic dGVzdDp0ZXN0"}
        headers = {**auth, "Origin": f"http://127.0.0.1:{self.server.server_port}"}
        reason = "Inventory assistant does not need export access."
        def resolve(evidence_id=3, endpoint=path, request_headers=headers):
            return self.request(endpoint, body=json.dumps({"reason": reason, "evidence_id": evidence_id}),
                                headers={**request_headers, "Content-Type": "application/json"})

        self.assertEqual(resolve()[0], 404)
        self.server.dashboard_authorization = auth["Authorization"].encode()
        self.server.dashboard_username = "staging-reviewer"
        self.assertEqual(resolve(request_headers={})[0], 401)
        self.assertEqual(resolve(request_headers=auth)[0], 403)
        self.assertEqual(self.request(path, body=b"{}", headers=headers)[0], 400)
        self.assertEqual(resolve(evidence_id=True)[0], 400)
        self.assertEqual(resolve()[0], 422)
        self.assertEqual(resolve(endpoint=path.replace("/1/", "/9/"))[0], 404)
        self.assertEqual(self.request(path.replace("resolve", "acknowledge"), body=b"", headers=headers)[0], 200)
        self.assertEqual(resolve(1)[0], 422)
        self.assertEqual(resolve(2)[0], 422)
        with patch.object(self.server.collector, "resolve", side_effect=sqlite3.OperationalError):
            self.assertEqual(resolve()[0], 503)
        status, body = resolve()
        self.assertEqual(status, 200)
        recorded = json.loads(body)
        self.assertEqual(recorded["resolved_by"], "staging-reviewer")
        self.assertEqual(recorded["evidence_id"], 3)
        self.assertEqual(recorded["resolution_reason"], reason)
        self.assertEqual(datetime.fromisoformat(recorded["resolved_at"]).utcoffset(), timedelta(0))

        self.server.collector = Collector(self.database, self.policy, TOKENS)
        self.assertEqual(self.post(event)[0], 200)
        self.assertEqual(json.loads(resolve()[1]), recorded)
        status, fresh = self.post(dict(event, event_id="fresh-attempt"))
        self.assertEqual(status, 201)
        self.assertEqual(json.loads(fresh)["finding"], "TOOL_OUTSIDE_POLICY")
        rows = {row["event_id"]: row for row in self.server.collector.timeline(private=True)}
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[event["event_id"]]["resolved_at"], recorded["resolved_at"])
        self.assertIsNone(rows["fresh-attempt"]["resolved_at"])
        self.assertNotIn("resolution_reason", self.server.collector.timeline()[0])

    def test_recurrence_links_only_new_matching_alerts_after_resolution(self):
        original = dict(self.event, target="inventory.export", outcome="blocked")
        self.assertEqual(self.post(original)[0], 201)
        self.assertEqual(self.post(dict(original, event_id="verification"))[0], 201)
        collector = self.server.collector
        collector.acknowledge(1, "staging-reviewer")
        resolved = collector.resolve(1, "staging-reviewer", "Lookup access only.", 2)
        self.assertEqual(self.post(original)[0], 200)
        self.assertEqual(collector.timeline(private=True)[-1]["recurrence_count"], 0)

        fresh = dict(original, event_id="fresh-export")
        self.assertEqual(self.post(fresh)[0], 201)
        self.assertEqual(self.post(fresh)[0], 200)
        self.assertEqual(self.post(dict(original, event_id="different-tool", target="inventory.delete"))[0], 201)
        other_app = dict(original, event_id="different-app", app="change-review-app")
        self.assertEqual(self.post(other_app, Authorization=f"Bearer {TOKENS['change-review-app']}")[0], 201)
        self.assertEqual(self.post(dict(original, event_id="late-history", sent_at="2026-01-01T00:00:00Z"))[0], 201)

        reopened = Collector(self.database, self.policy, TOKENS)
        rows = {row["event_id"]: row for row in reopened.timeline(private=True)}
        self.assertEqual(rows["e1"]["recurrence_count"], 1)
        recurring = rows["fresh-export"]
        self.assertEqual(recurring["prior_incident_id"], 1)
        self.assertEqual(recurring["prior_resolution_reason"], resolved["resolution_reason"])
        self.assertEqual(recurring["prior_evidence_id"], 2)
        self.assertIsNone(recurring["resolved_at"])
        for event_id in ("verification", "different-tool", "different-app", "late-history"):
            with self.subTest(event_id=event_id):
                self.assertIsNone(rows[event_id]["prior_incident_id"])
        self.assertNotIn("prior_incident_id", reopened.timeline()[0])

        reopened.acknowledge(3, "staging-reviewer")
        self.assertEqual(self.post(dict(original, event_id="second-verification"))[0], 201)
        reopened.resolve(3, "staging-reviewer", "Latest review.", 7)
        self.assertEqual(self.post(dict(original, event_id="next-export"))[0], 201)
        latest = reopened.timeline(private=True)[0]
        self.assertEqual(latest["prior_incident_id"], 3)
        self.assertEqual(latest["prior_resolution_reason"], "Latest review.")

    def test_private_monitor_requires_sign_in_without_breaking_ingestion(self):
        self.server.dashboard_authorization = b"Basic dGVzdDp0ZXN0"
        event = dict(self.event, kind="egress", target="export.example", outcome="blocked")
        self.assertEqual(self.post(event)[0], 201)
        for path in ("/", "/api/live", "/api/collector/timeline",
                     "/api/collector/incidents/1.json", "/api/collector/incidents/1.md",
                     "/api/connected-incident", "/api/collector/policy-lab", "/metrics"):
            with self.subTest(path=path):
                self.assertEqual(self.request(path)[0], 401)
        auth = {"Authorization": "Basic dGVzdDp0ZXN0"}
        status, content = self.request("/api/collector/timeline", headers=auth)
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(content)["private"])
        self.assertEqual(json.loads(content)["events"][0]["target"], "export.example")
        self.assertEqual(self.request("/api/collector/incidents/1.json", headers=auth)[0], 200)
        self.assertEqual(self.request("/api/collector/timeline", headers={
            **auth, "Host": "outside.example",
        })[0], 400)

    def test_connected_incident_refresh_includes_new_alert(self):
        endpoint = "/api/connected-incident"
        self.assertEqual(json.loads(self.request(endpoint)[1]), {"enabled": False})
        self.server.incident_review = {
            "reviewed_at": "2026-01-15T09:00:00Z", "service": "inventory-app",
            "pull_request": "#42", "ecosystem": "pip", "package": "GitPython",
            "advisory_id": "GHSA-2mqj-m65w-jghx",
        }
        advisory = {"ghsa_id": "GHSA-2mqj-m65w-jghx", "vulnerabilities": [
            {"package": {"ecosystem": "pip", "name": "GitPython"}, "vulnerable_version_range": "< 3.1.41"},
        ]}
        with patch("network_watch_dashboard.incident_timeline.fetch_advisory", return_value=advisory) as fetch:
            self.assertIsNone(json.loads(self.request(endpoint)[1])["report"])
            for index, target in enumerate(("export.example", "staging-export.example"), 1):
                event = dict(self.event, event_id=f"alert-{index}", kind="egress", target=target,
                             outcome="blocked", sent_at=f"2026-01-15T09:{index:02d}:00Z")
                self.assertEqual(self.post(event)[0], 201)
                status, body = self.request(endpoint)
                self.assertEqual(status, 200)
                report = json.loads(body)["report"]
                self.assertEqual(report["relationship"], "unconfirmed")
                self.assertEqual(len(report["timeline"]), index + 1)
                self.assertEqual(report["timeline"][-1]["target"], target)
            self.assertEqual(fetch.call_count, 3)
        with patch("network_watch_dashboard.incident_timeline.fetch_advisory", side_effect=OSError):
            self.assertEqual(self.request(endpoint)[0], 503)
        with patch("network_watch_dashboard.incident_timeline.fetch_advisory", return_value={}):
            self.assertEqual(self.request(endpoint)[0], 422)

    def test_rejects_invalid_or_unauthorized_requests(self):
        self.assertEqual(self.post(self.event, Host="remote.invalid")[0], 403)
        self.assertEqual(self.post(self.event, Origin="http://127.0.0.1")[0], 403)
        self.assertEqual(self.post(self.event, Authorization="")[0], 401)
        self.assertEqual(self.post(dict(self.event, app="change-review-app"))[0], 401)
        self.assertEqual(self.post(dict(self.event, app="unconfigured"))[0], 401)
        for headers, body in [
            ({}, '"wrong content type"'),
            ({"Content-Type": "application/json"}, ""),
            ({"Content-Type": "application/json"}, "a" * 4097),
            ({"Content-Type": "application/json", "Transfer-Encoding": "chunked"}, "1"),
            ({"Content-Type": "application/json"}, "{"),
        ]:
            self.assertEqual(self.request(EVENTS, body=body, headers=headers)[0], 400)
        self.assertEqual(self.post([])[0], 400)
        for fields in ({"target": None}, {"version": True}, {"version": 2}, {"extra": "payload"},
                       {"request_id": "bad id"}, {"target": "https://host/token"},
                       {"kind": "other"}, {"outcome": "sent"}):
            with self.subTest(fields=fields):
                self.assertEqual(self.post(dict(self.event, **fields))[0], 422)
        with patch.object(self.server.collector, "record", side_effect=sqlite3.OperationalError):
            self.assertEqual(self.post(self.event)[0], 503)
        self.assertEqual(json.loads(self.request("/api/collector/timeline")[1])["events"], [])
        self.server.collector = None
        self.assertEqual(self.post(self.event)[0], 404)
        self.assertEqual(json.loads(self.request("/api/collector/timeline")[1]),
                         {"enabled": False, "events": []})

    def test_policy_lab_replays_without_mutating_history(self):
        self.assertEqual(self.post(self.event)[0], 201)
        self.assertEqual(self.post(dict(self.event, event_id="e2", kind="egress",
                                        target="unapproved.example.invalid", outcome="blocked"))[0], 201)
        self.assertEqual(self.post(dict(self.event, event_id="e3", app="change-review-app",
                                        target="change.apply", outcome="blocked"),
                                   Authorization=f"Bearer {TOKENS['change-review-app']}")[0], 201)
        route = "/api/collector/policy-lab"
        status, data = self.request(route)
        self.assertEqual(status, 200)
        policies = json.loads(data)
        self.assertEqual(policies["current"], self.policy)
        before = self.request("/api/collector/timeline")[1]
        headers = {"Origin": f"http://127.0.0.1:{self.server.server_port}",
                   "Content-Type": "application/json"}
        status, payload = self.request(route, body=json.dumps(policies["example"]), headers=headers)
        self.assertEqual(status, 200)
        result = json.loads(payload)
        self.assertEqual(result["evaluated"], 3)
        for category, expected in {
            "new": (None, "TOOL_OUTSIDE_POLICY"),
            "cleared": ("EGRESS_OUTSIDE_POLICY", None),
            "unchanged": ("TOOL_OUTSIDE_POLICY", "TOOL_OUTSIDE_POLICY"),
        }.items():
            alert, = result[category]
            self.assertEqual((alert["current_finding"], alert["proposed_finding"]), expected)
        self.assertEqual(self.request("/api/collector/timeline")[1], before)
        self.assertEqual(json.loads(self.request(route)[1])["current"], self.policy)
        self.assertEqual(self.request(route, body="{}")[0], 403)
        self.assertEqual(self.request(route, body="", headers=headers)[0], 400)
        self.assertEqual(self.request(route, body="{", headers=headers)[0], 422)
        self.assertEqual(self.request(route, body=json.dumps({"different-app": next(iter(self.policy.values()))}),
                                      headers=headers)[0], 422)
        with patch.object(self.server.collector, "review_events", side_effect=sqlite3.OperationalError):
            self.assertEqual(self.request(route, body=json.dumps(self.policy), headers=headers)[0], 503)
        self.server.collector = None
        self.assertEqual(self.request(route, body="{}", headers=headers)[0], 404)

    def test_policy_lab_filters_history_and_preserves_both_policies(self):
        collector = self.server.collector
        proposal = json.loads(json.dumps(self.policy))
        proposal["inventory-app"]["tools"] = []
        proposal["inventory-app"]["egress_hosts"].append("unapproved.example.invalid")
        events = [
            ("start", "inventory-app", "tool_call", "inventory.read", "2026-01-01T00:00:00+00:00"),
            ("cleared", "inventory-app", "egress", "unapproved.example.invalid", "2026-01-01T00:01:00+00:00"),
            ("unchanged", "inventory-app", "guardrail", "guard.demo", "2026-01-01T00:02:00+00:00"),
            ("other", "change-review-app", "tool_call", "change.apply", "2026-01-01T00:01:00+00:00"),
            ("at-end", "inventory-app", "guardrail", "guard.demo", "2026-01-01T00:03:00+00:00"),
            ("old", "inventory-app", "guardrail", "guard.demo", "2025-12-31T23:59:59+00:00"),
            ("retired", "retired-app", "guardrail", "guard.demo", "2026-01-01T00:01:00+00:00"),
        ]
        events.extend((f"recent-{i}", "inventory-app", "guardrail", "guard.demo",
                       "2026-01-01T01:00:00+00:00") for i in range(101))
        with closing(collector.connect()) as db, db:
            db.executemany("""
                INSERT INTO collected_event(app, event_id, request_id, kind, target, outcome, received_at)
                VALUES (?, ?, 'review-1', ?, ?, 'blocked', ?)
            """, [(app, event_id, kind, target, at) for event_id, app, kind, target, at in events])
        self.assertEqual(len(collector.timeline()), 100)
        self.assertTrue(all(row["event_id"].startswith("recent-") for row in collector.timeline()))
        route = "/api/collector/policy-lab"
        body = json.dumps(proposal)
        headers = {"Origin": f"http://127.0.0.1:{self.server.server_port}",
                   "Content-Type": "application/json"}
        filters = {"app": "inventory-app", "start": "2025-12-31T19:00:00-05:00", "end": "2026-01-01T00:03:00Z"}
        status, response = self.request(route + "?" + urlencode(filters), body=body, headers=headers)
        self.assertEqual(status, 200)
        report = json.loads(response)
        self.assertEqual(report["evaluated"], 3)
        self.assertEqual(report["filters"], {
            "app": "inventory-app", "start": "2026-01-01T00:00:00+00:00",
            "end": "2026-01-01T00:03:00+00:00", "time_field": "received_at",
        })
        self.assertEqual(report["proposed_policy"], proposal)
        self.assertEqual(report["current_policy"], self.policy)
        for category, event_id in (("new", "start"), ("cleared", "cleared"), ("unchanged", "unchanged")):
            self.assertEqual([row["event_id"] for row in report[category]], [event_id])
        full = collector.compare_policy(proposal)
        self.assertEqual(full["evaluated"], len(events))
        self.assertIn("UNKNOWN_APP", {row["current_finding"] for row in full["unchanged"]})
        for query in ("app=missing", "app=inventory-app&app=change-review-app", "unknown=x",
                      "start=2026-01-01", "start=2026-01-01T00:04:00Z&end=2026-01-01T00:03:00Z"):
            with self.subTest(query=query):
                self.assertEqual(self.request(route + "?" + query, body=body, headers=headers)[0], 422)
        with patch.object(collector, "connect") as connection:
            connection.return_value.execute.return_value.fetchall.return_value = [None] * 10_001
            with self.assertRaisesRegex(ValueError, "More than 10,000"):
                collector.review_events(None, None, None)

    def test_metrics_lag_stale_counters_and_legacy_schema(self):
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("DROP TABLE collected_event")
            db.execute("""CREATE TABLE collected_event (
                id INTEGER PRIMARY KEY, app TEXT NOT NULL, event_id TEXT NOT NULL,
                request_id TEXT NOT NULL, kind TEXT NOT NULL, target TEXT NOT NULL,
                outcome TEXT NOT NULL, received_at TEXT NOT NULL, finding TEXT,
                UNIQUE(app, event_id)
            )""")
        collector = Collector(self.database, self.policy, TOKENS)
        self.server.collector = collector
        now = datetime.now(timezone.utc)
        payload = self.request("/metrics")[1].decode()
        self.assertIn('watch_collector_app_stale{app="inventory-app"} 1', payload)
        self.assertNotIn('watch_collector_event_lag_seconds{app=', payload)
        date = (now - timedelta(seconds=3)).isoformat()
        event = dict(self.event, target="invalid.tool", sent_at=date)
        self.assertEqual(self.post(event)[0], 201)
        self.assertEqual(self.post(event)[0], 200)
        self.assertEqual(self.post(dict(event, sent_at=now.isoformat()))[0], 422)
        self.assertEqual(self.post(dict(event, event_id="future",
                                        sent_at=(now + timedelta(hours=1)).isoformat()))[0], 422)
        payload = self.request("/metrics")[1].decode()
        self.assertIn('watch_collector_app_stale{app="inventory-app"} 0', payload)
        self.assertIn('watch_collector_events_total{app="inventory-app"} 1', payload)
        self.assertIn('watch_collector_alerts_total{app="inventory-app"} 1', payload)
        self.assertIn('watch_collector_dropped_events_total{reason="invalid"} 2', payload)
        self.assertRegex(payload, r'watch_collector_event_lag_seconds\{app="inventory-app"\} 3\.')
        later = collector.metrics(now + timedelta(minutes=3))
        self.assertIn('watch_collector_app_stale{app="inventory-app"} 1', later)
        self.assertEqual(self.request("/metrics", headers={"Host": "remote.invalid"})[0], 400)
        with patch.object(collector, "metrics", side_effect=sqlite3.OperationalError):
            self.assertEqual(self.request("/metrics")[0], 503)
        self.server.collector = Collector(self.database, self.policy, TOKENS)
        payload = self.request("/metrics")[1].decode()
        self.assertIn('watch_collector_alerts_total{app="inventory-app"} 1', payload)
        self.assertIn('watch_collector_dropped_events_total{reason="invalid"} 0', payload)

    def test_redaction_precedes_persistence_and_exports(self):
        secret = "fictional-do-not-store"
        event = dict(self.event, kind="egress", outcome="blocked",
                     target=f"https://user:{secret}@forbidden.example/private?token={secret}#{secret}",
                     context={"request": {"headers": {"Authorization": secret}}, "api_key": secret})
        status, data = self.post(event)
        self.assertEqual(status, 201)
        row = json.loads(data)
        self.assertEqual(row["target"], "forbidden.example")
        self.assertNotIn("context", row)
        self.assertEqual(self.post(dict(event, context={"different_secret": "rotated"}))[0], 200)
        self.assertEqual(self.post(dict(event, event_id="bad", context="invalid"))[0], 422)
        status, body = self.post(dict(event, sent_at=secret))
        self.assertEqual(status, 422)
        self.assertNotIn(secret.encode(), body)
        self.assertEqual(self.post(dict(event, event_id="bad", target="https://[broken"))[0], 422)
        self.assertEqual(self.post(dict(event, event_id="bad", target=f"ftp://user:{secret}@host"))[0], 422)
        for suffix in ("md", "json"):
            self.assertNotIn(secret.encode(), self.request(f"/api/collector/incidents/{row['id']}.{suffix}")[1])
        self.assertNotIn(secret.encode(), self.database.read_bytes())

    def test_retention_preserves_recent_exports_and_counter_history(self):
        collector = Collector(self.database, self.policy, TOKENS, retention_seconds=60)
        self.server.collector = collector
        old, _ = collector.record(dict(self.event, target="unexpected.old", outcome="blocked"))
        recent, _ = collector.record(dict(self.event, event_id="recent", target="unexpected.new", outcome="blocked"))
        now = datetime.now(timezone.utc)
        with closing(collector.connect()) as db, db:
            db.execute("UPDATE collected_event SET received_at = ? WHERE id = ?",
                       ((now - timedelta(seconds=70)).isoformat(), old["id"]))
        self.assertEqual(collector.prune(now), 1)
        self.assertEqual(self.request(f"/api/collector/incidents/{old['id']}.json")[0], 404)
        self.assertEqual(self.request(f"/api/collector/incidents/{recent['id']}.md")[0], 200)
        self.assertIn('watch_collector_alerts_total{app="inventory-app"} 2', collector.metrics(now))
        self.assertEqual(collector.prune(now + timedelta(seconds=120)), 1)
        new, _ = Collector(self.database, self.policy, TOKENS, 60).record(self.event)
        self.assertGreater(new["id"], recent["id"])

    def test_retention_retries_failed_sweep(self):
        collector = self.server.collector
        with patch.object(collector.stop_cleanup, "wait", side_effect=[False, False, True]), patch.object(
            collector, "prune", side_effect=[sqlite3.OperationalError, 1]
        ) as prune:
            collector.cleanup_loop()
        self.assertEqual(prune.call_count, 2)
        self.assertIn("watch_collector_retention_errors_total 1", collector.metrics(datetime.now(timezone.utc)))
        with self.assertRaises(ValueError):
            Collector(self.database, self.policy, TOKENS, 0)

    def test_configuration_validation(self):
        old = TOKENS["inventory-app"]
        for tokens in ({}, [], dict.fromkeys(TOKENS, "x" * 32), dict(TOKENS, **{"inventory-app": "short"}),
                       *(dict(TOKENS, **{"inventory-app": value}) for value in (
                           [], None, {}, [old, "short"], [old, old], [old, None], [old, TOKENS["change-review-app"]],
                           [old, "c" * 32, "d" * 32]))):
            with self.subTest(tokens=tokens), self.assertRaises(ValueError):
                Collector(self.database, self.policy, tokens)
        with patch.dict("os.environ", {"WATCH_COLLECTOR_TOKENS": "{}"}):
            self.assertEqual(main(["--collector-policy", str(POLICY), "--db", str(self.database)]), 2)
        with patch.dict("os.environ", {"WATCH_COLLECTOR_TOKENS": json.dumps(TOKENS)}), patch(
            "network_watch_dashboard.ThreadingHTTPServer"
        ) as server:
            server.return_value.__enter__.return_value.serve_forever.side_effect = KeyboardInterrupt
            self.assertEqual(main(["--collector-policy", str(POLICY), "--db", str(self.database)]), 0)
