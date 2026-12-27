from contextlib import closing
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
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

    def test_configuration_validation(self):
        for tokens in ({}, [], dict.fromkeys(TOKENS, "x" * 32), dict(TOKENS, **{"inventory-app": "short"})):
            with self.subTest(tokens=tokens), self.assertRaises(ValueError):
                Collector(self.database, self.policy, tokens)
        with patch.dict("os.environ", {"WATCH_COLLECTOR_TOKENS": "{}"}):
            self.assertEqual(main(["--collector-policy", str(POLICY), "--db", str(self.database)]), 2)
        with patch.dict("os.environ", {"WATCH_COLLECTOR_TOKENS": json.dumps(TOKENS)}), patch(
            "network_watch_dashboard.ThreadingHTTPServer"
        ) as server:
            server.return_value.__enter__.return_value.serve_forever.side_effect = KeyboardInterrupt
            self.assertEqual(main(["--collector-policy", str(POLICY), "--db", str(self.database)]), 0)
