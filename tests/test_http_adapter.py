from collections import Counter
from contextlib import contextmanager, closing
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

from ai_agent_network_watch import read_policy
from network_watch_adapter import DeliveryRejectedError, DeliveryResult, HTTPAuditAdapter, QueueFullError
from network_watch_dashboard import DashboardHandler
from network_watch_dashboard.collector import Collector

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
sys.path.insert(0, str(EXAMPLES))
from queued_collector_demo import record_sample

TOKENS = {"inventory-app": "a" * 32, "change-review-app": "b" * 32}


class HTTPAdapterTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def adapter(self, app="inventory-app", port=8765, **options):
        return HTTPAuditAdapter(self.directory / f"{app}.sqlite3", app, TOKENS[app],
                                collector_url=f"http://127.0.0.1:{port}", **options)

    def test_both_apps_queue_offline_and_dedupe_lost_acknowledgments(self):
        collector_path = self.directory / "collector.sqlite3"
        policy = read_policy(EXAMPLES / "collector-policy.json")
        lost = set()
        attempts = Counter()

        class DropFirstAcknowledgment(DashboardHandler):
            def respond(self, payload, content_type, filename=None, status=200):
                if self.path == "/api/collector/events":
                    row = json.loads(payload)
                    event_id = row["event_id"]
                    attempts[event_id] += 1
                    if event_id in lost:
                        lost.remove(event_id)
                        return
                return super().respond(payload, content_type, filename, status)

        @contextmanager
        def running(port):
            with ThreadingHTTPServer(("127.0.0.1", port), DropFirstAcknowledgment) as server:
                server.collector = Collector(collector_path, policy, TOKENS)
                worker = Thread(target=server.serve_forever)
                worker.start()
                try:
                    yield server
                finally:
                    server.shutdown()
                    worker.join()

        with running(0) as server:
            port = server.server_port
            for app in TOKENS:
                adapter = self.adapter(app, port)
                record_sample(adapter)
                self.assertEqual(adapter.flush(), DeliveryResult(2, 0))

        queued = {}
        for app in TOKENS:
            adapter = self.adapter(app, port, max_attempts=2, retry_delay=0)
            queued[app] = record_sample(adapter)
            with patch("network_watch_adapter.sleep") as delay:
                self.assertEqual(adapter.flush(), DeliveryResult(0, 2))
                delay.assert_called_once_with(0)
            lost.add(queued[app][0])

        with running(port) as server:
            for app in TOKENS:
                adapter = self.adapter(app, port, max_attempts=1)
                self.assertEqual(adapter.pending_count(), 2)
                self.assertEqual(adapter.flush(), DeliveryResult(0, 2))
                adapter = self.adapter(app, port)
                self.assertEqual(adapter.flush(limit=1), DeliveryResult(1, 1))
                self.assertEqual(adapter.flush(), DeliveryResult(1, 0))
                self.assertEqual(adapter.flush(), DeliveryResult(0, 0))
            timeline = server.collector.timeline()

        self.assertEqual(len(timeline), 8)
        for app, ids in queued.items():
            rows = [row for row in reversed(timeline) if row["app"] == app and row["event_id"] in ids]
            self.assertEqual([row["event_id"] for row in rows], ids)
            self.assertEqual([row["outcome"] for row in rows], ["allowed", "blocked"])
            self.assertEqual(len({row["request_id"] for row in rows}), 1)
            self.assertEqual([attempts[event_id] for event_id in ids], [2, 1])

    def test_replacing_a_token_loses_no_events_even_if_the_old_one_is_removed_first(self):
        policy = read_policy(EXAMPLES / "collector-policy.json")
        old, new = TOKENS["inventory-app"], "n" * 32
        sent = []

        def deliver(accepted, token):
            """Restart the collector with these tokens, then send one event from a restarted app."""
            with ThreadingHTTPServer(("127.0.0.1", port), DashboardHandler) as server:
                server.collector = Collector(self.directory / "rotation.db", policy, dict(TOKENS, **{
                    "inventory-app": accepted}))
                worker = Thread(target=server.serve_forever)
                worker.start()
                try:
                    app = HTTPAuditAdapter(self.directory / "rotation-queue.db", "inventory-app", token,
                                           collector_url=f"http://127.0.0.1:{port}", retry_delay=0)
                    sent.append(app.tool_call("inventory.read", outcome="allowed"))
                    try:
                        return app.flush()
                    except DeliveryRejectedError as error:
                        return error.status, app.pending_count()
                finally:
                    server.shutdown()
                    worker.join()
                    stored[:] = [row["event_id"] for row in reversed(server.collector.timeline())]

        stored = []
        with ThreadingHTTPServer(("127.0.0.1", 0), DashboardHandler) as reserved:
            port = reserved.server_port
        self.assertEqual(deliver(old, old), DeliveryResult(1, 0))
        self.assertEqual(deliver([new, old], old), DeliveryResult(1, 0))
        self.assertEqual(deliver([new, old], new), DeliveryResult(1, 0))
        self.assertEqual(deliver([new, old], TOKENS["change-review-app"]), (401, 1))
        self.assertEqual(deliver(new, old), (401, 2))
        self.assertEqual(deliver([new], new), DeliveryResult(3, 0))
        self.assertEqual(stored, sent)

    def test_validation_queue_limit_and_safe_metadata(self):
        adapter = self.adapter(max_events=1)
        event_id = adapter.network_request("https://user:secret@host.invalid/x?token=secret", outcome="allowed")
        with closing(sqlite3.connect(adapter.path)) as db:
            payload = db.execute("SELECT payload FROM queued_event").fetchone()[0]
        self.assertNotIn(b"secret", payload)
        self.assertNotIn(TOKENS["inventory-app"].encode(), adapter.path.read_bytes())
        self.assertEqual(json.loads(payload)["request_id"], event_id)
        with self.assertRaises(QueueFullError):
            adapter.guardrail("blocked.tool", outcome="blocked")
        with self.assertRaises(ValueError):
            self.adapter(port=1234)
        for options in ({"max_events": 0}, {"max_attempts": 11}, {"timeout": float("nan")},
                        {"timeout": 0}, {"retry_delay": 6}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.adapter(**options)
        for url in ("https://127.0.0.1:8765", "http://elsewhere:8765", "http://127.0.0.1:8765/path"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                HTTPAuditAdapter(adapter.path, adapter.app, TOKENS[adapter.app], collector_url=url)
        for app, token in (("", TOKENS[adapter.app]), (adapter.app, "invalid")):
            with self.assertRaises(ValueError):
                HTTPAuditAdapter(adapter.path, app, token)
        with self.assertRaises(ValueError):
            adapter.tool_call("name with space", outcome="allowed")
        with self.assertRaises(ValueError):
            adapter.tool_call("read", outcome="invalid")
        with self.assertRaises(ValueError):
            adapter.tool_call("read", outcome="allowed", request_id="")
        with self.assertRaises(ValueError):
            adapter.flush(limit=0)

    def test_transient_responses_and_permanent_rejection_keep_queued_event(self):
        adapter = self.adapter(max_attempts=2, retry_delay=0)
        event_id = adapter.guardrail("demo.guard", outcome="blocked")
        with patch("network_watch_adapter.HTTPConnection") as connection, patch("network_watch_adapter.sleep") as delay:
            response = connection.return_value.getresponse.return_value.__enter__.return_value
            for status in (503, 429, 408, 201):
                response.status = status
                response.read.return_value = b'{"event_id":"different"}'
                self.assertEqual(adapter.flush(), DeliveryResult(0, 1))
            self.assertEqual(delay.call_count, 4)
            response.status = 401
            with self.assertRaises(DeliveryRejectedError) as rejected:
                adapter.flush()
            self.assertEqual(rejected.exception.status, 401)
            self.assertEqual(rejected.exception.event_id, event_id)
            self.assertEqual(adapter.pending_count(), 1)
            response.status = 201
            response.read.return_value = json.dumps({"event_id": event_id}).encode()
            self.assertEqual(adapter.flush(), DeliveryResult(1, 0))
            self.assertEqual(connection.return_value.request.call_count, 10)
