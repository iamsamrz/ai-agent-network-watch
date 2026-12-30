"""Serve fictional replays and optional local live monitoring on loopback."""
import argparse
from base64 import b64encode
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import sqlite3
from pathlib import Path
import sys
from threading import Lock, Thread
from urllib.parse import parse_qs

from ai_agent_network_watch import evaluate, read_policy, render_report, timestamp
from network_watch_dashboard.collector import DEFAULT_RETENTION_SECONDS, Collector, markdown
from network_watch_dashboard.incident_timeline import refresh_timeline
from network_watch_dashboard.live import LiveMonitor
from network_watch_dashboard.reminders import RecurrenceReminders
from network_watch_dashboard.languages import PROGRAMS, run_language

ROOT = Path(__file__).resolve().parent
SAMPLES = ROOT / "samples"
REPLAY_TIME = timestamp("2026-01-01T12:00:10Z")
EVENTS_PATH = "/api/collector/events"
HOSTNAME = re.compile(r"(?=.{1,253}$)[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*")
REPLAYS = {"/api/healthy": "healthy", "/api/red-team": "red-team-replay"}
# Look up download names so request text never reaches a response header.
LANGUAGE_DOWNLOADS = {name: f"{name}-example.md" for name in PROGRAMS}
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

    def dashboard_authorized(self):
        expected = getattr(self.server, "dashboard_authorization", None)
        if expected is None:
            return True
        if self.headers.get("Host") != self.local_host:
            self.send_error(400, "Use the displayed loopback address")
            return False
        supplied = self.headers.get("Authorization", "").encode("latin-1")
        if compare_digest(supplied, expected):
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="WhyFlagged Incident Monitor", charset="UTF-8"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def do_POST(self):
        path, _, query = self.path.partition("?")
        if self.path == EVENTS_PATH:
            self.collect_event()
            return
        if not self.dashboard_authorized():
            return
        acknowledgement = re.fullmatch(r"/api/collector/incidents/([1-9][0-9]{0,17})/acknowledge", self.path)
        if acknowledgement:
            self.acknowledge_incident(int(acknowledgement[1]))
            return
        resolution = re.fullmatch(r"/api/collector/incidents/([1-9][0-9]{0,17})/resolve", self.path)
        if resolution:
            self.resolve_incident(int(resolution[1]))
            return
        if path == "/api/collector/policy-lab":
            self.compare_policy(query)
            return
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

    def json_response(self, data, status=200):
        self.respond(json.dumps(data).encode(), "application/json; charset=utf-8", status=status)

    def acknowledge_incident(self, incident_id):
        collector = getattr(self.server, "collector", None)
        username = getattr(self.server, "dashboard_username", None)
        if collector is None or not getattr(self.server, "dashboard_authorization", None) or not username:
            self.send_error(404)
            return
        if self.headers.get("Origin") != f"http://{self.local_host}":
            self.send_error(403, "Acknowledge from the private Incident Monitor")
            return
        if self.headers.get("Content-Length") not in (None, "0") or self.headers.get("Transfer-Encoding"):
            self.send_error(400, "Acknowledgement takes no input")
            return
        try:
            acknowledgement = collector.acknowledge(incident_id, username)
        except sqlite3.Error:
            self.send_error(503, "Collector storage unavailable")
            return
        if acknowledgement is None:
            self.send_error(404)
            return
        self.json_response(acknowledgement)

    def resolve_incident(self, incident_id):
        collector = getattr(self.server, "collector", None)
        username = getattr(self.server, "dashboard_username", None)
        if collector is None or not getattr(self.server, "dashboard_authorization", None) or not username:
            self.send_error(404)
            return
        if self.headers.get("Origin") != f"http://{self.local_host}":
            self.send_error(403, "Resolve from the private Incident Monitor")
            return
        length = self.headers.get("Content-Length", "")
        if (not re.fullmatch(r"[1-9][0-9]{0,3}", length) or int(length) > 4096
                or self.headers.get("Transfer-Encoding")
                or self.headers.get_content_type() != "application/json"):
            self.json_response({"error": "Expected a JSON resolution up to 4096 bytes."}, 400)
            return
        self.connection.settimeout(5)
        try:
            data = json.loads(self.rfile.read(int(length)))
            if not isinstance(data, dict) or data.keys() != {"reason", "evidence_id"}:
                raise ValueError
            reason, evidence_id = data["reason"], data["evidence_id"]
            if (not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500
                    or type(evidence_id) is not int or not 0 < evidence_id < 10**18):
                raise ValueError
        except (ValueError, TimeoutError):
            self.json_response({"error": "Provide a resolution reason and a valid evidence event ID."}, 400)
            return
        try:
            result = collector.resolve(incident_id, username, reason.strip(), evidence_id)
        except ValueError as error:
            self.json_response({"error": str(error)}, 422)
            return
        except sqlite3.Error:
            self.send_error(503, "Collector storage unavailable")
            return
        if result is None:
            self.send_error(404)
            return
        self.json_response(result)

    def event_host_allowed(self):
        return self.headers.get("Host") == self.local_host

    def collect_event(self):
        collector = getattr(self.server, "collector", None)
        if collector is None:
            self.send_error(404)
            return
        if not self.event_host_allowed() or self.headers.get("Origin") is not None:
            self.send_error(403, "Use a collector client with the configured address")
            return
        length = self.headers.get("Content-Length", "")
        if (not re.fullmatch(r"[1-9][0-9]{0,3}", length) or int(length) > 4096
                or self.headers.get("Transfer-Encoding")
                or self.headers.get_content_type() != "application/json"):
            collector.note_drop("malformed")
            self.send_error(400, "Expected a JSON body of 1 to 4096 bytes")
            return
        self.connection.settimeout(5)
        try:
            event = json.loads(self.rfile.read(int(length)))
            if not isinstance(event, dict) or not isinstance(event.get("app"), str):
                raise ValueError("expected an event with an app")
        except (ValueError, TimeoutError):
            collector.note_drop("malformed")
            self.json_response({"error": "Malformed event"}, 400)
            return
        if not collector.authorized(event["app"], self.headers.get("Authorization", "")):
            collector.note_drop("unauthorized")
            self.json_response({"error": "Invalid application credentials"}, 401)
            return
        try:
            record, created = collector.record(event)
        except ValueError as error:
            collector.note_drop("invalid")
            self.json_response({"error": str(error)}, 422)
        except sqlite3.Error:
            collector.note_drop("unavailable")
            self.json_response({"error": "Collector storage unavailable; retry with the same event ID"}, 503)
        else:
            self.json_response(record, 201 if created else 200)

    def compare_policy(self, query):
        collector = getattr(self.server, "collector", None)
        if collector is None:
            self.send_error(404)
            return
        if self.headers.get("Host") != self.local_host or self.headers.get("Origin") != f"http://{self.local_host}":
            self.send_error(403, "Open Policy Lab from the local dashboard")
            return
        length = self.headers.get("Content-Length", "")
        if (not re.fullmatch(r"[1-9][0-9]{0,4}", length) or int(length) > 65536
                or self.headers.get("Transfer-Encoding")
                or self.headers.get_content_type() != "application/json"):
            self.json_response({"error": "Expected a JSON policy up to 64 KiB"}, 400)
            return
        self.connection.settimeout(5)
        try:
            proposed = json.loads(self.rfile.read(int(length)))
            fields = parse_qs(query, keep_blank_values=True, strict_parsing=True, max_num_fields=3) if query else {}
            if fields.keys() - {"app", "start", "end"} or any(len(items) != 1 for items in fields.values()):
                raise ValueError("Use one app, start, and end filter at most")
            result = collector.compare_policy(proposed, **{name: items[0] for name, items in fields.items()})
        except (ValueError, TimeoutError) as error:
            self.json_response({"error": str(error)}, 422)
        except sqlite3.Error:
            self.json_response({"error": "Collector storage unavailable"}, 503)
        else:
            self.json_response(result)

    def do_GET(self):
        if not self.dashboard_authorized():
            return
        if self.path == "/metrics" and getattr(self.server, "collector", None):
            allowed = {self.local_host, getattr(self.server, "metrics_host", None)}
            if self.headers.get("Host", "") not in allowed:
                self.send_error(400, "Use the configured scrape address")
                return
            try:
                payload = self.server.collector.metrics(datetime.now(timezone.utc))
            except sqlite3.Error:
                self.send_error(503, "Collector storage unavailable")
            else:
                self.respond(payload.encode(), "text/plain; version=0.0.4; charset=utf-8")
            return
        if self.headers.get("Host") != self.local_host:
            self.send_error(400, "Use the displayed loopback address")
            return
        collector = getattr(self.server, "collector", None)
        if self.path == "/api/connected-incident":
            review = getattr(self.server, "incident_review", None)
            if not collector or review is None:
                self.json_response({"enabled": False})
                return
            try:
                report = refresh_timeline(review, collector)
            except (KeyError, TypeError, ValueError, OverflowError) as error:
                self.json_response({"enabled": True, "error": f"Invalid incident evidence: {error}"}, 422)
            except (OSError, sqlite3.Error):
                self.json_response({"enabled": True, "error": "Advisory or collector temporarily unavailable"}, 503)
            else:
                self.json_response({"enabled": True, "report": report})
            return
        export = re.fullmatch(r"/api/collector/incidents/([1-9][0-9]{0,17})\.(json|md)", self.path)
        if collector and self.path == "/api/collector/policy-lab":
            self.json_response({
                "current": collector.policy,
                "example": json.loads((SAMPLES / "proposed-policy.json").read_text(encoding="utf-8")),
            })
            return
        private = getattr(self.server, "dashboard_authorization", None) is not None
        focused = re.fullmatch(r"/api/collector/incidents/([1-9][0-9]{0,17})", self.path)
        if self.path == "/api/collector/timeline" or focused:
            if focused and (not private or collector is None):
                self.send_error(404)
                return
            incident_id = int(focused[1]) if focused else None
            events = collector.timeline(private=private, incident_id=incident_id) if collector else []
            data = {"enabled": collector is not None, "events": events}
            if private:
                data["private"] = True
                reminders = getattr(self.server, "reminders", None)
                if reminders is not None:
                    reminders.add_history(data["events"])
            self.json_response(data)
            return
        if export and collector:
            incident_id = int(export[1])
            report = collector.incident(incident_id)
            if report is None:
                self.send_error(404)
                return
            is_markdown = export[2] == "md"
            data = markdown(report) if is_markdown else json.dumps(report, indent=2) + "\n"
            content_type = "text/markdown" if is_markdown else "application/json"
            self.respond(data.encode(), f"{content_type}; charset=utf-8",
                         f"collector-incident-{incident_id}.{'md' if is_markdown else 'json'}")
            return
        filename = None
        incident_page = re.fullmatch(r"/incidents/[1-9][0-9]{0,17}", self.path)
        if self.path in STATIC or (incident_page and private and collector):
            resource, content_type = STATIC["/" if incident_page else self.path]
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
            filename = LANGUAGE_DOWNLOADS[name]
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
            # Restrict download names to safe ASCII and strip header delimiters.
            filename = re.sub(r"[^A-Za-z0-9_.-]", "_", filename)
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self'; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
        )
        self.end_headers()
        self.wfile.write(payload)


class IntakeHandler(DashboardHandler):
    """Accept collector events and refuse everything else, including the dashboard."""

    timeout = 10  # Drop clients that connect and stop sending.

    def parse_request(self):
        # Refuse here so no current or future dashboard route is reachable on this port.
        if not super().parse_request():
            return False
        if self.command != "POST" or self.path != EVENTS_PATH:
            self.send_error(404)
            return False
        return True

    def event_host_allowed(self):
        name, _, port = self.headers.get("Host", "").partition(":")
        return name.lower() == self.server.intake_host and re.fullmatch(r"[0-9]{0,5}", port) is not None


@contextmanager
def intake_server(bind, port, host, collector):
    with ThreadingHTTPServer((bind, port), IntakeHandler) as server:
        server.collector = collector
        server.intake_host = host
        worker = Thread(target=server.serve_forever, name="collector-intake")
        worker.start()
        try:
            yield server
        finally:
            server.shutdown()
            worker.join()


def _read_secret(name, default=""):
    """Read a secret from an optional mounted UTF-8 file."""
    filename = os.environ.get(name + "_FILE")
    if filename:
        if name in os.environ:
            raise ValueError(f"Set only one of {name} and {name}_FILE")
        return Path(filename).read_text(encoding="utf-8").rstrip("\r\n")
    return os.environ.get(name, default)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-monitor", action="store_true", help="Require sign-in for the loopback dashboard")
    parser.add_argument("--port", type=int, default=8765, help="Local port (default: 8765)")
    parser.add_argument(
        "--container-network", action="store_true",
        help="Listen on the container network; publish its port on host loopback only",
    )
    parser.add_argument("--events", type=Path, help="Live audit snapshot (JSON Lines)")
    parser.add_argument("--policy", type=Path, help="Policy for the live snapshot")
    parser.add_argument("--incident-review", type=Path, help="Enable the connected timeline using PR review JSON")
    parser.add_argument("--collector-policy", type=Path, help="Enable HTTP collection using this policy")
    parser.add_argument("--collector-retention-seconds", type=int, default=DEFAULT_RETENTION_SECONDS,
                        help="Collector event retention in seconds (default: 30 days)")
    parser.add_argument("--intake-port", type=int,
                        help="Also accept events, and nothing else, on this port. Put a TLS proxy in front of it")
    parser.add_argument("--intake-host", help="Hostname that remote apps use to reach the intake port")
    parser.add_argument("--db", type=Path, default=Path("watch-incidents.sqlite3"))
    parser.add_argument("--interval", type=int, default=5, help="Live polling interval in seconds")
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    if (args.intake_port is None) != (args.intake_host is None):
        parser.error("--intake-port and --intake-host must be specified together")
    if args.intake_port is not None:
        if not args.collector_policy:
            parser.error("--intake-port requires --collector-policy")
        if not 0 <= args.intake_port <= 65535:
            parser.error("--intake-port must be between 0 and 65535")
        args.intake_host = args.intake_host.lower()
        if not HOSTNAME.fullmatch(args.intake_host):
            parser.error("--intake-host must be a hostname without a scheme, port or path")
    if (args.events is None) != (args.policy is None):
        parser.error("--events and --policy must be specified together")
    if args.interval < 1:
        parser.error("--interval must be at least 1 second")
    authorization = None
    username = None
    if args.private_monitor:
        password = os.environ.get("WHYFLAGGED_MONITOR_PASSWORD", "")
        if args.container_network or not args.collector_policy:
            parser.error("--private-monitor requires a loopback collector")
        if len(password) < 24:
            parser.error("Set WHYFLAGGED_MONITOR_PASSWORD to at least 24 characters")
        username = os.environ.get("WHYFLAGGED_MONITOR_USERNAME", "monitor")
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.@-]{0,63}", username):
            parser.error("WHYFLAGGED_MONITOR_USERNAME must be a valid account name")
        authorization = b"Basic " + b64encode(f"{username}:{password}".encode("utf-8"))
    reminder_port = os.environ.get("WHYFLAGGED_REMINDER_WEBHOOK_PORT", "")
    reminder_token = os.environ.get("WHYFLAGGED_REMINDER_WEBHOOK_TOKEN", "")
    if reminder_port or reminder_token:
        if (not args.private_monitor or not re.fullmatch(r"[1-9][0-9]{0,4}", reminder_port)
                or int(reminder_port) > 65535 or not re.fullmatch(r"[!-~]{32,256}", reminder_token)):
            parser.error("Reminders require private mode, a loopback webhook port, and a 32–256 character webhook token")
    if args.incident_review and not args.collector_policy:
        parser.error("--incident-review requires --collector-policy")
    if args.db.resolve() in {path.resolve() for path in (args.events, args.policy, args.collector_policy, args.incident_review) if path}:
        parser.error("--db must be separate from the policy and event files")
    try:
        monitor = (
            LiveMonitor(args.events, args.policy, args.db, args.interval) if args.events else None
        )
        collector = None
        if args.collector_policy:
            tokens = json.loads(_read_secret("WATCH_COLLECTOR_TOKENS", "{}"))
            collector = Collector(
                args.db, read_policy(args.collector_policy), tokens, args.collector_retention_seconds,
            )
        review = json.loads(args.incident_review.read_text(encoding="utf-8")) if args.incident_review else None
        bind = "0.0.0.0" if args.container_network else "127.0.0.1"
        with (
            ThreadingHTTPServer((bind, args.port), DashboardHandler) as server,
            monitor or nullcontext(),
            collector or nullcontext(),
        ):
            server.monitor = monitor
            server.collector = collector
            server.dashboard_authorization = authorization
            server.dashboard_username = username
            server.incident_review = review
            server.metrics_host = f"watch:{server.server_port}" if args.container_network else None
            server.language_lock = Lock()
            server.language_reports = {}
            monitor_url = f"http://127.0.0.1:{server.server_port}"
            reminders = (RecurrenceReminders(collector, int(reminder_port), reminder_token, monitor_url, username)
                         if reminder_port else nullcontext())
            server.reminders = reminders if reminder_port else None
            intake = (intake_server(bind, args.intake_port, args.intake_host, collector)
                      if args.intake_port is not None else nullcontext())
            with reminders, intake as intake_http:
                print(f"Dashboard: {monitor_url}", flush=True)
                if intake_http:
                    print(f"Event intake: http://{bind}:{intake_http.server_port} for {args.intake_host}", flush=True)
                server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"dashboard error: {exc}", file=sys.stderr)
        return 2
