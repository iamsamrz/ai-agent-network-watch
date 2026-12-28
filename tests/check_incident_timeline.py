"""Verify the timeline against public GitHub metadata and a real local collector."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread

from ai_agent_network_watch import read_policy
from network_watch_dashboard import DashboardHandler
from network_watch_dashboard.collector import Collector

ROOT = Path(__file__).resolve().parents[1]
TOKEN = "a" * 32

with TemporaryDirectory() as work, ThreadingHTTPServer(("127.0.0.1", 0), DashboardHandler) as server:
    server.collector = Collector(
        Path(work) / "history.sqlite3", read_policy(ROOT / "examples/collector-policy.json"),
        {"inventory-app": TOKEN, "change-review-app": "b" * 32},
    )
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        event = dict(version=1, app="inventory-app", event_id="staging-42", request_id="pr-42",
                     kind="egress", target="export.example", outcome="blocked",
                     sent_at="2026-01-15T09:12:00Z")
        client = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
        try:
            client.request("POST", "/api/collector/events", json.dumps(event), {
                "Content-Type": "application/json", "Authorization": f"Bearer {TOKEN}",
            })
            response = client.getresponse()
            payload = json.loads(response.read())
            assert response.status == 201, payload
        finally:
            client.close()
        result = subprocess.check_output([
            sys.executable, str(ROOT / "ai_agent_network_watch.py"), "incident-timeline",
            "--review", str(ROOT / "examples/incident-review.json"),
            "--collector-port", str(server.server_port), "--incident-id", str(payload["id"]),
        ], text=True)
        report = json.loads(result)
        advisory, runtime = report["timeline"]
        assert report["relationship"] == "unconfirmed"
        assert advisory["advisory_id"] == "GHSA-2mqj-m65w-jghx"
        assert advisory["kind"] == "dependency_advisory" and advisory["affected_ranges"]
        assert runtime["kind"] == "runtime_alert" and runtime["target"] == "export.example"
        assert runtime["finding"] == "EGRESS_OUTSIDE_POLICY"
        print(result, end="")
    finally:
        server.shutdown()
        worker.join()
