"""Serve the fictional audit replays over a loopback-only HTTP dashboard."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys

from ai_agent_network_watch import evaluate, read_policy, render_report, timestamp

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
    def do_GET(self):
        expected_host = f"127.0.0.1:{self.server.server_port}"
        if self.headers.get("Host") != expected_host:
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
        else:
            self.send_error(404)
            return
        self.send_response(200)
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
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    try:
        with ThreadingHTTPServer(("127.0.0.1", args.port), DashboardHandler) as server:
            print(f"Dashboard: http://127.0.0.1:{server.server_port}", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except OSError as exc:
        print(f"dashboard error: {exc}", file=sys.stderr)
        return 2
