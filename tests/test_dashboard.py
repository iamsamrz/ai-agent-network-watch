from contextlib import ExitStack, contextmanager, redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
from queue import Queue
import signal
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError
from urllib.request import urlopen
import sys
from threading import Lock, Thread
import unittest
from unittest.mock import patch

import ai_agent_network_watch as watch
import network_watch_dashboard as dashboard
from network_watch_dashboard import languages


class DashboardTests(unittest.TestCase):
    def test_packaged_samples_match_cli_examples(self):
        examples = Path(__file__).resolve().parents[1] / "examples"
        for name in ("policy.json", "healthy.jsonl", "red-team-replay.jsonl"):
            with self.subTest(name=name):
                self.assertEqual(
                    (dashboard.SAMPLES / name).read_bytes(), (examples / name).read_bytes()
                )

    def test_download_names_are_specific_and_cannot_split_headers(self):
        incident = {"id": 7}
        collector = type("StubCollector", (), {
            "incident": lambda self, number: incident if number == 7 else None,
        })()
        with ThreadingHTTPServer(("127.0.0.1", 0), dashboard.DashboardHandler) as server, \
                patch.object(dashboard, "markdown", return_value="report"):
            server.collector = collector
            server.language_reports = {"shell": "report"}
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()

            def get(path):
                connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                try:
                    connection.request("GET", path)
                    response = connection.getresponse()
                    response.read()
                    return response.status, response.headers
                finally:
                    connection.close()

            try:
                for path, name in [
                    ("/api/healthy.md", "healthy-replay.md"),
                    ("/api/red-team.md", "red-team-replay.md"),
                    ("/api/language/shell.md", "shell-example.md"),
                    ("/api/collector/incidents/7.json", "collector-incident-7.json"),
                    ("/api/collector/incidents/7.md", "collector-incident-7.md"),
                ]:
                    with self.subTest(path=path):
                        status, headers = get(path)
                        self.assertEqual(status, 200)
                        self.assertEqual(
                            headers.get_all("Content-Disposition"), [f'attachment; filename="{name}"']
                        )
                for path in [
                    "/api/language/shell%0d%0aX-Injected:%20yes.md",
                    "/api/collector/incidents/7%0d%0aX-Injected:%20yes.json",
                ]:
                    with self.subTest(path=path):
                        status, headers = get(path)
                        self.assertEqual(status, 404)
                        self.assertNotIn("X-Injected", headers)
            finally:
                server.shutdown()
                thread.join(timeout=5)

        captured = []
        handler = type("CapturingHandler", (), {
            "send_response": lambda self, status: None,
            "send_header": lambda self, name, value: captured.append((name, value)),
            "end_headers": lambda self: None,
            "wfile": io.BytesIO(),
        })()
        dashboard.DashboardHandler.respond(
            handler, b"{}", "application/json", 'x"\r\nX-Injected: yes.json'
        )
        disposition = dict(captured)["Content-Disposition"]
        self.assertEqual(disposition, 'attachment; filename="x___X-Injected__yes.json"')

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
                status, _, live = get("/api/live")
                self.assertEqual(status, 200)
                self.assertEqual(json.loads(live), {"enabled": False})
                self.assertEqual(get("/api/missing")[0], 404)
                self.assertEqual(get("/", {"Host": "other.example"})[0], 400)
            finally:
                server.shutdown()
                thread.join(timeout=5)

    def test_language_sources_match_command_line_examples(self):
        examples = Path(__file__).resolve().parents[1] / "examples" / "multilanguage"
        for bundled in languages.EXAMPLES.iterdir():
            with self.subTest(name=bundled.name):
                self.assertEqual(bundled.read_bytes(), (examples / bundled.name).read_bytes())

    def test_language_post_runs_only_local_allowlisted_examples(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), dashboard.DashboardHandler) as server:
            server.language_lock = Lock()
            server.language_reports = {}
            origin = f"http://127.0.0.1:{server.server_port}"
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()

            def request(path, method="POST", sender=origin, body=None):
                connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                try:
                    connection.request(method, path, body=body, headers={"Origin": sender})
                    result = connection.getresponse()
                    return result.status, result.read()
                finally:
                    connection.close()

            try:
                self.assertEqual(request("/api/language/shell", sender="https://example.test")[0], 403)
                self.assertEqual(request("/api/language/unknown")[0], 404)
                self.assertEqual(request("/unexpected")[0], 404)
                self.assertEqual(request("/api/language/shell", body="extra")[0], 400)
                self.assertEqual(request("/api/language/shell.md", method="GET")[0], 404)
                with server.language_lock:
                    self.assertEqual(request("/api/language/shell")[0], 409)
                code, body = request("/api/language/shell")
                self.assertEqual(code, 200)
                data = json.loads(body)
                self.assertEqual(len(data["findings"]), 2)
                self.assertEqual(
                    {(row["code"], row["outcome"]) for row in data["findings"]},
                    {("EGRESS_OUTSIDE_POLICY", "blocked"), ("TOOL_OUTSIDE_POLICY", "blocked")},
                )
                code, report = request(data["download"], method="GET")
                self.assertEqual(code, 200)
                self.assertIn(b"Findings: 2", report)
                with patch.object(languages.subprocess, "run", side_effect=FileNotFoundError):
                    code, error = request("/api/language/java")
                    self.assertEqual(code, 422)
                    self.assertIn("javac", json.loads(error)["error"])
                with patch.object(
                    languages.subprocess, "run", side_effect=subprocess.TimeoutExpired("javac", 15)
                ), self.assertRaisesRegex(ValueError, "failed while running javac"):
                    languages.run_language("java")
            finally:
                server.shutdown()
                worker.join(timeout=5)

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

    def test_container_binding_preserves_loopback_browser_url(self):
        output = io.StringIO()
        with patch.object(dashboard, "ThreadingHTTPServer") as server_type, redirect_stdout(output):
            server = server_type.return_value.__enter__.return_value
            server.server_port = 8765
            server.serve_forever.side_effect = KeyboardInterrupt
            self.assertEqual(dashboard.main(["--container-network"]), 0)
        server_type.assert_called_once_with(("0.0.0.0", 8765), dashboard.DashboardHandler)
        self.assertIn("http://127.0.0.1:8765", output.getvalue())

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

    def test_live_cli_validates_paths_and_interval(self):
        for args, message in (
            (["--events", "events.jsonl"], "specified together"),
            (["--interval", "0"], "at least 1 second"),
            (["--events", "events.jsonl", "--policy", "policy.json", "--db", "events.jsonl"],
             "must be separate"),
        ):
            with self.subTest(args=args):
                errors = io.StringIO()
                with redirect_stderr(errors), self.assertRaises(SystemExit):
                    dashboard.main(args)
                self.assertIn(message, errors.getvalue())

    def test_incident_opens_and_clears_and_exports_after_restarts(self):
        with TemporaryDirectory() as directory:
            events = Path(directory) / "events.jsonl"
            database = Path(directory) / "incidents.sqlite3"
            policy = dashboard.SAMPLES / "policy.json"

            def publish(payload):
                pending = events.with_suffix(".tmp")
                pending.write_text(payload, encoding="utf-8")
                os.replace(pending, events)

            now = datetime.now(timezone.utc).isoformat()
            healthy = "".join(json.dumps({
                "app": app, "kind": "heartbeat", "timestamp": now,
            }) + "\n" for app in watch.read_policy(policy))
            violation = json.dumps({
                "app": "inventory-assistant", "kind": "egress", "timestamp": now,
                "target": "outside.example.test", "outcome": "blocked",
            }) + "\n"

            @contextmanager
            def launch():
                with subprocess.Popen([
                    sys.executable, "-c",
                    "from ai_agent_network_watch import main; raise SystemExit(main())",
                    "dashboard", "--port", "0", "--interval", "1",
                    "--events", str(events), "--policy", str(policy), "--db", str(database),
                ], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as process:
                    output = Queue()
                    Thread(target=lambda: output.put(process.stdout.readline()), daemon=True).start()
                    try:
                        url = output.get(timeout=10).strip().split()[-1]
                        yield url
                    finally:
                        process.send_signal(signal.SIGINT)
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=5)

            def await_snapshot(url, condition):
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline:
                    with urlopen(url + "/api/live", timeout=3) as response:
                        snapshot = json.load(response)
                    if condition(snapshot):
                        return snapshot
                    time.sleep(.1)
                self.fail(f"Unexpected monitor state: {snapshot}")

            publish(healthy)
            with launch() as url:
                await_snapshot(url, lambda data: data["updated"] and data["active"] == 0)
                publish(healthy + violation)
                opened = await_snapshot(url, lambda data: data["active"] == 1)
                incident = opened["incidents"][0]
                report_path = f"/api/incidents/{incident['id']}.md"
                with urlopen(url + report_path, timeout=3) as response:
                    self.assertIn(b"Status: Open", response.read())
                publish("{malformed")
                invalid = await_snapshot(url, lambda data: data["error"])
                self.assertEqual(invalid["incidents"], [incident])

            with launch() as url:
                restarted = await_snapshot(url, lambda data: data["error"])
                self.assertEqual(restarted["incidents"], [incident])
                publish(healthy)
                cleared = await_snapshot(
                    url, lambda data: data["active"] == 0 and not data["error"]
                )
                self.assertEqual(cleared["incidents"][0]["id"], incident["id"])
                self.assertIsNotNone(cleared["incidents"][0]["cleared_at"])
                with urlopen(url + report_path, timeout=3) as response:
                    cleared_report = response.read()
                    self.assertIn(b"Cleared:", cleared_report)

            with launch() as url:
                await_snapshot(url, lambda data: data["updated"])
                with urlopen(url + report_path, timeout=3) as response:
                    self.assertEqual(response.read(), cleared_report)
                    self.assertIn("attachment", response.headers["Content-Disposition"])
                with self.assertRaises(HTTPError) as missing:
                    urlopen(url + "/api/incidents/9999.md", timeout=3)
                self.assertEqual(missing.exception.code, 404)
                missing.exception.close()
                publish(healthy + violation)
                recurring = await_snapshot(url, lambda data: data["active"] == 1)
                self.assertEqual(len(recurring["incidents"]), 2)
                self.assertNotEqual(recurring["incidents"][0]["id"], incident["id"])
