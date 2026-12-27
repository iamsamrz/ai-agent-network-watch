import html
import io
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
from contextlib import redirect_stderr
from unittest.mock import patch

import ai_agent_network_watch as watch

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
COMMAND = [
    sys.executable, str(ROOT / "watch.py"),
    "--policy", str(EXAMPLES / "policy.json"),
]


def replay(name, *arguments):
    return subprocess.run(
        COMMAND + ["--events", str(EXAMPLES / name), "--at", "2026-01-01T12:00:10Z", *arguments],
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

    def test_markdown_report_preserves_exit_codes(self):
        with TemporaryDirectory() as directory:
            report = Path(directory) / "replay.md"
            result = replay("red-team-replay.jsonl", "--report", str(report))
            self.assertEqual(result.returncode, 3, result.stderr)
            self.assertEqual(len(result.stdout.splitlines()), 4)
            output = html.unescape(report.read_text(encoding="utf-8"))
            self.assertIn("Findings: 4", output)
            self.assertIn("| inventory-assistant | EGRESS_OUTSIDE_POLICY | blocked |", output)
            self.assertIn("| change-reviewer | HEARTBEAT_MISSING_OR_STALE | review |", output)
            result = replay("healthy.jsonl", "--report", str(report))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("No findings.", report.read_text(encoding="utf-8"))

    def test_markdown_report_cannot_overwrite_inputs_or_run_in_watch_mode(self):
        events = EXAMPLES / "healthy.jsonl"
        before = events.read_bytes()
        result = replay("healthy.jsonl", "--report", str(events))
        self.assertEqual(result.returncode, 2)
        self.assertIn("must be separate", result.stderr)
        self.assertEqual(events.read_bytes(), before)
        with TemporaryDirectory() as directory:
            report = Path(directory) / "report.md"
            result = subprocess.run(
                COMMAND + ["--events", str(events), "--watch", "1", "--report", str(report)],
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("one-shot replay", result.stderr)
            self.assertFalse(report.exists())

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

    def test_malformed_policy_variants(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "policy.json"
            for payload in (
                [], {}, {" ": {}}, {"app": []},
                {"app": {"heartbeat_seconds": True}},
                {"app": {"heartbeat_seconds": 0}},
                {"app": {"heartbeat_seconds": 10, "tools": [" "]}},
            ):
                with self.subTest(payload=payload):
                    path.write_text(json.dumps(payload), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        watch.read_policy(path)

    def test_invalid_event_fields_identify_the_line(self):
        now = watch.timestamp("2026-01-01T12:00:10Z")
        event = {
            "timestamp": "2026-01-01T12:00:00Z", "app": "inventory-assistant",
            "kind": "egress", "target": "inventory.example.test", "outcome": "allowed",
        }
        with TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            for payload in (
                [], {**event, "timestamp": 1}, {**event, "timestamp": "2026-01-01T12:00:00"},
                {**event, "timestamp": "2026-01-01T12:00:11Z"}, {**event, "app": " "},
                {**event, "kind": "unknown"}, {**event, "target": ""}, {**event, "outcome": "maybe"},
            ):
                with self.subTest(payload=payload):
                    path.write_text("\n" + json.dumps(payload), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, "event line 2"):
                        watch.evaluate(path, watch.read_policy(EXAMPLES / "policy.json"), now)

    def test_unknown_app_and_missing_heartbeat(self):
        now = watch.timestamp("2026-01-01T12:00:10Z")
        with TemporaryDirectory() as directory:
            path = Path(directory) / "events.jsonl"
            path.write_text(
                '{"timestamp":"2026-01-01T12:00:00Z","app":"unregistered","kind":"heartbeat"}',
                encoding="utf-8",
            )
            self.assertEqual(
                watch.evaluate(path, watch.read_policy(EXAMPLES / "policy.json"), now),
                {
                    ("unregistered", "UNKNOWN_APP", "review"),
                    ("change-reviewer", "HEARTBEAT_MISSING_OR_STALE", "review"),
                    ("inventory-assistant", "HEARTBEAT_MISSING_OR_STALE", "review"),
                },
            )

    def test_watch_repeated_error_and_keyboard_interrupt(self):
        errors = io.StringIO()
        argv = COMMAND[1:] + ["--events", "missing-test-fixture", "--watch", "1"]
        with patch.object(sys, "argv", argv), patch.object(
            watch, "evaluate", side_effect=[OSError("fixture unavailable")] * 2
        ), patch.object(watch.time, "sleep", side_effect=[None, KeyboardInterrupt]), redirect_stderr(errors):
            self.assertEqual(watch.main(), 0)
        self.assertEqual(errors.getvalue(), "telemetry error: fixture unavailable\n")

    def test_watch_rejects_nonpositive_interval(self):
        result = subprocess.run(
            COMMAND + ["--events", str(EXAMPLES / "healthy.jsonl"), "--watch", "0"],
            capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--watch must be at least 1 second", result.stderr)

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
