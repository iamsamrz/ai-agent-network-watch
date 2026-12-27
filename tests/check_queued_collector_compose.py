"""Run both Python queue producers through a real Docker collector outage."""
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import secrets
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
APPS = ("inventory-app", "change-review-app")
URL = "http://127.0.0.1:8765/api/collector/timeline"


def timeline():
    with urlopen(URL, timeout=3) as response:
        return json.load(response)


def wait_for_collector():
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        try:
            if timeline()["enabled"]:
                return
        except OSError:
            time.sleep(0.5)
    raise AssertionError("Collector did not become ready")


def accepted_without_dequeue(path, token, event_id):
    """Model an acknowledgment lost after the released collector commits."""
    with closing(sqlite3.connect(path)) as db:
        queued_id, payload = db.execute(
            "SELECT event_id, payload FROM queued_event ORDER BY sequence LIMIT 1"
        ).fetchone()
    assert queued_id == event_id
    with closing(HTTPConnection("127.0.0.1", 8765, timeout=3)) as connection:
        connection.request("POST", "/api/collector/events", payload, {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
        })
        with connection.getresponse() as response:
            assert response.status == 201
            assert json.load(response)["event_id"] == event_id


def main():
    tokens = {app: secrets.token_urlsafe(32) for app in APPS}
    env = dict(os.environ, WATCH_COLLECTOR_TOKENS=json.dumps(tokens),
               WATCH_POLICY=str(ROOT / "examples/collector-policy.json"))
    published = env.get("WATCH_VERIFY_PUBLISHED_IMAGE") == "1"
    if published:
        assert env["WATCH_IMAGE"].startswith("ghcr.io/iamsamrz/ai-agent-network-watch:v")
    else:
        env["PYTHONPATH"] = str(ROOT)
    project = "watch-queued-" + secrets.token_hex(4)

    def compose(*args):
        subprocess.run(["docker", "compose", "-p", project, *args], cwd=ROOT, env=env, check=True)

    def sample(app, queue, *flags):
        stdout = subprocess.check_output([
            sys.executable, str(ROOT / "examples/queued_collector_demo.py"),
            "--app", app, "--queue", str(queue), *flags,
        ], cwd=queue.parent, env=env, text=True)
        return json.loads(stdout)

    with TemporaryDirectory() as directory:
        queues = {app: Path(directory) / f"{app}.sqlite3" for app in APPS}
        try:
            compose("up", "-d", "--no-build" if published else "--build", "watch")
            wait_for_collector()
            assert timeline()["events"] == []
            compose("stop", "watch")
            expected = {}
            for app, queue in queues.items():
                result = sample(app, queue)
                assert result["app"] == app and result["acknowledged"] == 0 and result["pending"] == 2
                expected[app] = result["recorded_event_ids"]
                assert len(expected[app]) == 2
            assert len(set(expected[APPS[0]] + expected[APPS[1]])) == 4

            compose("start", "watch")
            wait_for_collector()
            assert timeline()["events"] == []
            for app, queue in queues.items():
                accepted_without_dequeue(queue, tokens[app], expected[app][0])
                result = sample(app, queue, "--flush-only")
                assert result["recorded_event_ids"] == [] and result["acknowledged"] == 2
                assert result["pending"] == 0
                assert sample(app, queue, "--flush-only") == {
                    "app": app, "recorded_event_ids": [], "acknowledged": 0, "pending": 0,
                }

            rows = timeline()["events"]
            assert len(rows) == 4
            for app in APPS:
                delivered = [row for row in reversed(rows) if row["app"] == app]
                assert [row["event_id"] for row in delivered] == expected[app]
                assert [row["outcome"] for row in delivered] == ["allowed", "blocked"]
            report_directory = env.get("WATCH_QUEUE_REPORT_DIRECTORY")
            if report_directory:
                report = {
                    "image": env.get("WATCH_IMAGE"),
                    "queued_event_ids": expected,
                    "delivered_events": list(reversed(rows)),
                }
                output = Path(report_directory)
                output.mkdir(parents=True, exist_ok=True)
                (output / "queue-recovery.json").write_text(
                    json.dumps(report, indent=2) + "\n", encoding="utf-8"
                )
            print("Verified both sample apps queued two events during a Docker collector outage; "
                  "recovery delivered all four stable IDs exactly once, including lost-ack retries.")
        finally:
            compose("down", "--volumes")


if __name__ == "__main__":
    main()
