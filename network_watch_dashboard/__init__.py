"""Serve fictional replays and optional local live monitoring on loopback."""
import argparse
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import sqlite3
from pathlib import Path
import sys
from threading import Lock

from ai_agent_network_watch import evaluate, read_policy, render_report, timestamp
from network_watch_dashboard.live import LiveMonitor
from network_watch_dashboard.languages import PROGRAMS, run_language

ROOT = Path(__file__).resolve().parent
SAMPLES = ROOT / "samples"
REPLAY_TIME = timestamp("2026-01-01T12:00:10Z")
REPLAYS = {"/api/healthy": "healthy", "/api/red-team": "red-team-replay"}
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/dashboard.css": ("dashboard.css", "text/css; charset=utf-8"),
    "/dashboard.js": ("dashboard.js", "text/javascript; charset=utf-8"),
}


def replay(sample):
    policy = read_policy(SAMPLES / "policy.json")
    findings = evaluate(SAMPLES / f"{sample}.jsonl", policy, REPLAY_TIME)
    return sorted(policy), sorted(findings)


class DashboardHandler(BaseHTTPRequestHandler):
    @property
    def local_host(self):
        return f"127.0.0.1:{self.server.server_port}"

    def do_POST(self):
        if self.headers.get("Host") != self.local_host or self.headers.get("Origin") != f"http://{self.local_host}":
            self.send_error(403, "Run examples from the local dashboard")
            return
        name = self.path.removeprefix("/api/language/")
        if self.path != f"/api/language/{name}" or name not in PROGRAMS:
            self.send_error(404)
            return
        if self.headers.get("Content-Length") not in (None, "0") or self.headers.get("Transfer-Encoding"):
            self.send_error(400, "Example requests take no input")
            return
        if not self.server.language_lock.acquire(blocking=False):
            self.send_error(409, "Another language example is running")
            return
        try:
            data, report = run_language(name)
            self.server.language_reports[name] = report
            data["download"] = f"/api/language/{name}.md"
            self.respond(json.dumps(data).encode(), "application/json; charset=utf-8")
        except (OSError, ValueError) as error:
            self.respond(
                json.dumps({"error": str(error)}).encode(),
                "application/json; charset=utf-8", status=422,
            )
        finally:
            self.server.language_lock.release()

    def do_GET(self):
        if self.headers.get("Host") != self.local_host:
            self.send_error(400, "Use the displayed loopback address")
            return
        filename = None
        if self.path in STATIC:
            resource, content_type = STATIC[self.path]
            payload = (ROOT / resource).read_bytes()
        elif self.path in REPLAYS:
            content_type = "application/json; charset=utf-8"
            applications, result = replay(REPLAYS[self.path])
            findings = [
                {"app": app, "code": code, "outcome": outcome}
                for app, code, outcome in result
            ]
            payload = json.dumps({"applications": applications, "findings": findings}).encode("utf-8")
        elif self.path.endswith(".md") and self.path[:-3] in REPLAYS:
            sample = REPLAYS[self.path[:-3]]
            content_type = "text/markdown; charset=utf-8"
            filename = "healthy-replay.md" if sample == "healthy" else f"{sample}.md"
            _, findings = replay(sample)
            payload = render_report(findings, REPLAY_TIME).encode("utf-8")
        elif self.path.startswith("/api/language/") and self.path.endswith(".md"):
            name = self.path[len("/api/language/"):-3]
            report = getattr(self.server, "language_reports", {}).get(name)
            if report is None:
                self.send_error(404)
                return
            filename = f"{name}-example.md"
            content_type = "text/markdown; charset=utf-8"
            payload = report.encode()
        else:
            monitor = getattr(self.server, "monitor", None)
            incident = re.fullmatch(r"/api/incidents/([1-9][0-9]{0,17})\.md", self.path)
            if self.path == "/api/live":
                content_type = "application/json; charset=utf-8"
                if monitor is None:
                    payload = b'{"enabled": false}'
                else:
                    payload = json.dumps({"enabled": True, **monitor.snapshot()}).encode("utf-8")
            elif incident and monitor:
                incident_id = int(incident[1])
                report = monitor.store.export(incident_id)
                if report is None:
                    self.send_error(404)
                    return
                filename = f"incident-{incident_id}.md"
                content_type = "text/markdown; charset=utf-8"
                payload = report.encode("utf-8")
            else:
                self.send_error(404)
                return
        self.respond(payload, content_type, filename)

    def respond(self, payload, content_type, filename=None, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        if filename:
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(payload)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765, help="Local port (default: 8765)")
    parser.add_argument(
        "--container-network", action="store_true",
        help="Listen on the container network; publish its port on host loopback only",
    )
    parser.add_argument("--events", type=Path, help="Live audit snapshot (JSON Lines)")
    parser.add_argument("--policy", type=Path, help="Policy for the live snapshot")
    parser.add_argument("--db", type=Path, default=Path("watch-incidents.sqlite3"))
    parser.add_argument("--interval", type=int, default=5, help="Live polling interval in seconds")
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    if (args.events is None) != (args.policy is None):
        parser.error("--events and --policy must be specified together")
    if args.interval < 1:
        parser.error("--interval must be at least 1 second")
    if args.events and args.db.resolve() in {args.events.resolve(), args.policy.resolve()}:
        parser.error("--db must be separate from the policy and event files")
    try:
        monitor = (
            LiveMonitor(args.events, args.policy, args.db, args.interval) if args.events else None
        )
        bind = "0.0.0.0" if args.container_network else "127.0.0.1"
        with ThreadingHTTPServer((bind, args.port), DashboardHandler) as server, monitor or nullcontext():
            server.monitor = monitor
            server.language_lock = Lock()
            server.language_reports = {}
            print(f"Dashboard: http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, sqlite3.Error) as exc:
        print(f"dashboard error: {exc}", file=sys.stderr)
        return 2
