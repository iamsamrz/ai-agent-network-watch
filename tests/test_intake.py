from contextlib import closing, redirect_stderr
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
import io
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from network_watch_dashboard import IntakeHandler, intake_server, main
from network_watch_dashboard.collector import Collector

EVENTS = "/api/collector/events"
HOST = "collector.example.internal"
TOKEN = "s" * 32
POLICY = {"inventory-staging": {"tools": ["inventory.read"], "egress_hosts": [], "heartbeat_seconds": 60}}
EVENT = dict(version=1, app="inventory-staging", event_id="e1", request_id="r1",
             kind="tool_call", target="inventory.export", outcome="blocked")


def send(port, method="POST", path=EVENTS, event=EVENT, **headers):
    with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as client:
        client.request(method, path, json.dumps(event) if method == "POST" else None, {
            "Host": HOST, "Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json", **headers})
        with client.getresponse() as response:
            return response.status, response.read()


class IntakeTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.collector = Collector(self.directory / "events.db", POLICY, {"inventory-staging": TOKEN})

    def test_only_event_submissions_are_reachable(self):
        with intake_server("127.0.0.1", 0, HOST, self.collector) as server:
            port = server.server_port
            self.assertEqual(send(port)[0], 201)
            self.assertEqual(send(port)[0], 200)
            for path in ("/", "/dashboard.js", "/metrics", "/api/collector/timeline", EVENTS,
                         "/api/collector/incidents/1", "/api/collector/incidents/1.json", "/incidents/1"):
                with self.subTest(method="GET", path=path):
                    self.assertEqual(send(port, "GET", path)[0], 404)
            for path in ("/api/collector/incidents/1/acknowledge", "/api/collector/incidents/1/resolve",
                         "/api/collector/policy-lab", "/api/language/shell", EVENTS + "?x=1", EVENTS + "/",
                         "http://collector.example.internal" + EVENTS):
                with self.subTest(method="POST", path=path):
                    self.assertEqual(send(port, "POST", path)[0], 404)
            for method in ("HEAD", "PUT", "DELETE", "OPTIONS", "PATCH"):
                with self.subTest(method=method):
                    self.assertEqual(send(port, method)[0], 404)
            (alert,) = self.collector.timeline(private=True)
            self.assertIsNone(alert["acknowledged_at"])

    def test_requests_need_the_configured_host_and_app_token(self):
        with intake_server("127.0.0.1", 0, HOST, self.collector) as server:
            port = server.server_port
            for host in (HOST, HOST.upper(), HOST + ":8443"):
                with self.subTest(host=host):
                    self.assertIn(send(port, Host=host)[0], (200, 201))
            for host in ("127.0.0.1", f"127.0.0.1:{port}", "evil.example", HOST + ".evil.example",
                         HOST + ":x", HOST + ":1:2", ""):
                with self.subTest(host=host):
                    self.assertEqual(send(port, Host=host)[0], 403)
            self.assertEqual(send(port, Origin=f"https://{HOST}")[0], 403)
            self.assertEqual(send(port, Authorization="Bearer " + "x" * 32)[0], 401)
            self.assertEqual(send(port, event=dict(EVENT, app="other-app"))[0], 401)

    def test_silent_client_is_dropped_without_blocking_others(self):
        self.assertEqual(IntakeHandler.timeout, 10)
        with patch.object(IntakeHandler, "timeout", 0.2), \
                intake_server("127.0.0.1", 0, HOST, self.collector) as server:
            with closing(socket.create_connection(("127.0.0.1", server.server_port), timeout=5)) as silent:
                self.assertEqual(send(server.server_port)[0], 201)
                self.assertEqual(silent.recv(1), b"")

    def test_small_clock_lead_is_accepted_and_reported_as_no_lag(self):
        def at(event_id, **ahead):
            sent = datetime.now(timezone.utc) + timedelta(**ahead)
            return dict(EVENT, event_id=event_id, sent_at=sent.isoformat())

        with intake_server("127.0.0.1", 0, HOST, self.collector) as server:
            port = server.server_port
            early = at("clock-ahead", minutes=4)
            self.assertEqual(send(port, event=early)[0], 201)
            self.assertEqual(send(port, event=early)[0], 200)
            self.assertEqual(send(port, event=at("far-ahead", minutes=6))[0], 422)
        self.assertIn('event_lag_seconds{app="inventory-staging"} 0.0',
                      self.collector.metrics(datetime.now(timezone.utc)))

    def test_invalid_options_are_refused(self):
        policy = self.directory / "policy.json"
        policy.write_text(json.dumps(POLICY))
        collector = ["--collector-policy", str(policy)]
        for arguments, message in (
            (["--intake-port", "8768", *collector], "together"),
            (["--intake-host", HOST, *collector], "together"),
            (["--intake-port", "8768", "--intake-host", HOST], "requires --collector-policy"),
            (["--intake-port", "70000", "--intake-host", HOST, *collector], "between 0 and 65535"),
            *((["--intake-port", "8768", "--intake-host", host, *collector], "must be a hostname")
              for host in ("https://" + HOST, HOST + ":8443", HOST + "/x", "", "bad-", "a..b")),
        ):
            with self.subTest(arguments=arguments), redirect_stderr(io.StringIO()) as errors:
                with self.assertRaises(SystemExit):
                    main(arguments)
                self.assertIn(message, errors.getvalue())

    def test_dashboard_starts_both_ports_and_keeps_them_separate(self):
        policy = self.directory / "policy.json"
        policy.write_text(json.dumps(POLICY))
        environment = {**os.environ, "WATCH_COLLECTOR_TOKENS": json.dumps({"inventory-staging": TOKEN})}
        with subprocess.Popen([
            sys.executable, "-u", "-m", "ai_agent_network_watch", "dashboard", "--port", "0",
            "--collector-policy", str(policy), "--db", str(self.directory / "served.db"),
            "--intake-port", "0", "--intake-host", HOST.upper(),
        ], cwd=Path(__file__).resolve().parents[1], env=environment, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True) as process:
            try:
                dashboard = int(re.search(r":(\d+)$", process.stdout.readline().strip())[1])
                intake = int(re.search(r"127\.0\.0\.1:(\d+) for " + re.escape(HOST), process.stdout.readline())[1])
                self.assertEqual(send(intake)[0], 201)
                self.assertEqual(send(intake, "GET", "/api/collector/timeline")[0], 404)
                self.assertEqual(send(dashboard)[0], 403)
                status, body = send(dashboard, "GET", "/api/collector/timeline", Host=f"127.0.0.1:{dashboard}")
                self.assertEqual(status, 200)
                self.assertEqual([event["event_id"] for event in json.loads(body)["events"]], ["e1"])
            finally:
                process.terminate()
                process.wait(timeout=10)
