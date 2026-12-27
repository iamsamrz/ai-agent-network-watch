from contextlib import ExitStack, redirect_stderr, redirect_stdout
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import io
import json
from pathlib import Path
import sys
from threading import Thread
import unittest
from unittest.mock import patch

import ai_agent_network_watch as watch
import network_watch_dashboard as dashboard


class DashboardTests(unittest.TestCase):
    def test_packaged_samples_match_cli_examples(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        for name in ("policy.json", "healthy.jsonl", "red-team-replay.jsonl"):
            with self.subTest(name=name):
                self.assertEqual(
                    (dashboard.SAMPLES / name).read_bytes(), (examples / name).read_bytes()
                )

    def test_http_assets_and_replay_reports(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), dashboard.DashboardHandler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                def get(path, headers=None):
                    with self.subTest(path=path):
                        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                        try:
                            connection.request("GET", path, headers=headers or {})
                            response = connection.getresponse()
                            return response.status, dict(response.getheaders()), response.read()
                        finally:
                            connection.close()

                status, headers, page = get("/")
                self.assertEqual(status, 200)
                self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
                self.assertIn(b"Download Markdown report", page)
                for asset in ("/dashboard.css", "/dashboard.js"):
                    self.assertEqual(get(asset)[0], 200)
                for route, sample, count in [
                    ("/api/healthy", "healthy", 0), ("/api/red-team", "red-team-replay", 4),
                ]:
                    status, headers, payload = get(route)
                    self.assertEqual(status, 200)
                    self.assertEqual(headers["Cache-Control"], "no-store")
                    result = json.loads(payload)
                    self.assertEqual(result["applications"], ["change-reviewer", "inventory-assistant"])
                    self.assertEqual(len(result["findings"]), count)
                    policy = watch.read_policy(dashboard.SAMPLES / "policy.json")
                    findings = watch.evaluate(
                        dashboard.SAMPLES / f"{sample}.jsonl", policy, dashboard.REPLAY_TIME
                    )
                    status, headers, report = get(route + ".md")
                    self.assertEqual(status, 200)
                    self.assertIn("attachment", headers["Content-Disposition"])
                    self.assertEqual(
                        report.decode(), watch.render_report(findings, dashboard.REPLAY_TIME)
                    )
                self.assertEqual(get("/api/missing")[0], 404)
                self.assertEqual(get("/", {"Host": "other.example"})[0], 400)
            finally:
                server.shutdown()
                thread.join(timeout=5)

    def test_cli_dispatch_and_clean_shutdown(self):
        output = io.StringIO()
        with ExitStack() as stack:
            stack.enter_context(patch.object(sys, "argv", ["watch", "dashboard", "--port", "0"]))
            stack.enter_context(patch.object(
                dashboard.ThreadingHTTPServer, "serve_forever", side_effect=KeyboardInterrupt
            ))
            stack.enter_context(redirect_stdout(output))
            self.assertEqual(watch.main(), 0)
        self.assertRegex(output.getvalue(), r"Dashboard: http://127\.0\.0\.1:\d+")

    def test_cli_reports_invalid_or_unavailable_port(self):
        errors = io.StringIO()
        with redirect_stderr(errors), self.assertRaises(SystemExit) as exit_code:
            dashboard.main(["--port", "65536"])
        self.assertEqual(exit_code.exception.code, 2)
        self.assertIn("between 0 and 65535", errors.getvalue())

        errors = io.StringIO()
        with patch.object(dashboard, "ThreadingHTTPServer", side_effect=OSError("port in use")):
            with redirect_stderr(errors):
                self.assertEqual(dashboard.main([]), 2)
        self.assertIn("dashboard error: port in use", errors.getvalue())
