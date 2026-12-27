import json
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
COMMAND = [
    sys.executable, str(ROOT / "watch.py"),
    "--policy", str(EXAMPLES / "policy.json"),
]


def replay(name):
    return subprocess.run(
        COMMAND + ["--events", str(EXAMPLES / name), "--at", "2026-01-01T12:00:10Z"],
        capture_output=True, text=True, timeout=10,
    )


class MonitorTests(unittest.TestCase):
    def test_healthy_replay(self):
        result = replay("healthy.jsonl")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((result.stdout, result.stderr), ("", ""))

    def test_red_team_replay(self):
        result = replay("red-team-replay.jsonl")
        self.assertEqual(result.returncode, 3, result.stderr)
        alerts = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(alerts), 4)
        self.assertTrue(all(alert["action"] == "opened" for alert in alerts))
        self.assertEqual(
            {(alert["app"], alert["code"], alert["outcome"]) for alert in alerts},
            {
                ("inventory-assistant", "TOOL_OUTSIDE_POLICY", "allowed"),
                ("inventory-assistant", "EGRESS_OUTSIDE_POLICY", "blocked"),
                ("inventory-assistant", "GUARDRAIL_BLOCK", "blocked"),
                ("change-reviewer", "HEARTBEAT_MISSING_OR_STALE", "review"),
            },
        )

    def test_invalid_snapshot_exits_two(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            path.write_text("{invalid\n", encoding="utf-8")
            result = subprocess.run(
                COMMAND + ["--events", str(path)], capture_output=True,
                text=True, timeout=10,
            )
        self.assertEqual(result.returncode, 2)
        self.assertIn("event line 1", result.stderr)
        self.assertEqual(result.stdout, "")

    def test_watch_opens_and_clears_after_telemetry_error(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            now = datetime.now(timezone.utc).isoformat()
            healthy = [
                {"timestamp": now, "app": app, "kind": "heartbeat"}
                for app in ("inventory-assistant", "change-reviewer")
            ]
            blocked = {
                "timestamp": now, "app": "inventory-assistant", "kind": "egress",
                "target": "unapproved.example.test", "outcome": "blocked",
            }

            def publish(payload):
                pending = path.with_suffix(".tmp")
                pending.write_text(payload, encoding="utf-8")
                os.replace(pending, path)

            healthy_payload = "".join(json.dumps(event) + "\n" for event in healthy)
            publish(healthy_payload + json.dumps(blocked) + "\n")
            with subprocess.Popen(
                COMMAND + ["--events", str(path), "--watch", "1"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            ) as process:
                alerts, errors = Queue(), Queue()

                def collect(pipe, output):
                    for line in pipe:
                        output.put(line)

                readers = [
                    Thread(target=collect, args=(process.stdout, alerts), daemon=True),
                    Thread(target=collect, args=(process.stderr, errors), daemon=True),
                ]
                for reader in readers:
                    reader.start()
                try:
                    opened = json.loads(alerts.get(timeout=10))
                    self.assertEqual(opened, {
                        "action": "opened", "app": "inventory-assistant",
                        "code": "EGRESS_OUTSIDE_POLICY", "outcome": "blocked",
                    })
                    with self.assertRaises(Empty):
                        alerts.get(timeout=1.25)
                    publish("{invalid\n")
                    self.assertIn("event line 1", errors.get(timeout=10))
                    with self.assertRaises(Empty):
                        alerts.get(timeout=1.25)
                    publish(healthy_payload)
                    self.assertEqual(
                        json.loads(alerts.get(timeout=10)), {**opened, "action": "cleared"},
                    )
                finally:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=5)
                    for reader in readers:
                        reader.join(timeout=2)


if __name__ == "__main__":
    unittest.main()
