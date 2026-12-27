import io
import subprocess
import sys
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from network_watch_adapter import AuditAdapter, record_stream
from network_watch_dashboard.live import LiveMonitor


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class AdapterTests(unittest.TestCase):
    def test_sample_app_records_decisions_and_live_monitor_reconciles_them(self):
        run = runpy.run_path(str(EXAMPLES / "adapter_sample.py"))["run"]
        with TemporaryDirectory() as directory:
            events = Path(directory) / "audit.jsonl"
            monitor = LiveMonitor(
                events, EXAMPLES / "adapter-policy.json", Path(directory) / "history.sqlite3", 1
            )
            run(events, exercise=True)
            audit = [json.loads(line) for line in events.read_text().splitlines()]
            self.assertEqual(audit[0]["kind"], "heartbeat")
            self.assertEqual(
                [(event["kind"], event["target"], event["outcome"]) for event in audit[1:]],
                [
                    ("tool_call", "inventory.read", "allowed"),
                    ("egress", "127.0.0.1", "allowed"),
                    ("tool_call", "inventory.write", "blocked"),
                    ("egress", "unapproved.example.test", "blocked"),
                ],
            )
            monitor.poll(datetime.now(timezone.utc))
            snapshot = monitor.snapshot()
            self.assertIsNone(snapshot["error"])
            self.assertEqual(snapshot["active"], 2)
            self.assertEqual(
                {(item["code"], item["outcome"]) for item in snapshot["incidents"]},
                {("TOOL_OUTSIDE_POLICY", "blocked"), ("EGRESS_OUTSIDE_POLICY", "blocked")},
            )

            run(events, exercise=False)
            monitor.poll(datetime.now(timezone.utc))
            healthy = monitor.snapshot()
            self.assertEqual(healthy["active"], 0)
            self.assertEqual(len(healthy["incidents"]), 2)
            self.assertTrue(all(item["cleared_at"] for item in healthy["incidents"]))

    def test_snapshot_is_bounded_and_drops_url_details(self):
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        with TemporaryDirectory() as directory, patch("network_watch_adapter.datetime") as clock:
            clock.now.return_value = now
            events = Path(directory) / "audit.jsonl"
            audit = AuditAdapter(events, "test-app", max_events=1, retention_seconds=10)
            audit.tool_call("discarded", outcome="allowed")
            audit.heartbeat()
            audit.network_request(
                "https://user:fixture@API.EXAMPLE.test.:443/private?key=fixture#fragment",
                outcome="allowed",
            )
            text = events.read_text()
            rows = [json.loads(line) for line in text.splitlines()]
            self.assertEqual([row["kind"] for row in rows], ["heartbeat", "egress"])
            self.assertEqual(rows[-1]["target"], "api.example.test")
            for detail in ("fixture", "/private", "?key", "fragment", ":443"):
                self.assertNotIn(detail, text)
            clock.now.return_value = now + timedelta(seconds=11)
            audit.heartbeat()
            self.assertEqual([json.loads(line)["kind"] for line in events.read_text().splitlines()],
                             ["heartbeat"])

    def test_invalid_inputs_leave_snapshot_untouched(self):
        with TemporaryDirectory() as directory:
            events = Path(directory) / "audit.jsonl"
            for kwargs in ({"max_events": 0}, {"retention_seconds": -1}):
                with self.assertRaises(ValueError):
                    AuditAdapter(events, "test-app", **kwargs)
            with self.assertRaises(ValueError):
                AuditAdapter(events, " ")
            audit = AuditAdapter(events, "test-app")
            audit.heartbeat()
            before = events.read_bytes()
            for call, args, outcome in (
                (audit.tool_call, (" ",), "allowed"),
                (audit.tool_call, ("inventory.read",), "unknown"),
                (audit.network_request, (None,), "allowed"),
                (audit.network_request, ("file:///tmp/sample",), "allowed"),
                (audit.network_request, ("https:///missing-host",), "allowed"),
                (audit.network_request, ("https://./",), "allowed"),
                (audit.network_request, ("https://[invalid",), "allowed"),
            ):
                with self.subTest(args=args, outcome=outcome), self.assertRaises(ValueError):
                    call(*args, outcome=outcome)
            self.assertEqual(events.read_bytes(), before)

    def test_failed_replace_leaves_last_snapshot_and_no_temporary_file(self):
        with TemporaryDirectory() as directory:
            events = Path(directory) / "audit.jsonl"
            audit = AuditAdapter(events, "test-app")
            audit.heartbeat()
            before = events.read_bytes()
            with patch.object(Path, "replace", side_effect=OSError("test replace failed")):
                with self.assertRaisesRegex(OSError, "test replace failed"):
                    audit.tool_call("never-published", outcome="allowed")
            self.assertEqual(events.read_bytes(), before)
            self.assertEqual(list(Path(directory).iterdir()), [events])
            audit.heartbeat()
            self.assertNotIn("never-published", events.read_text())


    def test_record_command_accepts_metadata_from_standard_input(self):
        with TemporaryDirectory() as directory:
            events = Path(directory) / "audit.jsonl"
            command = [
                sys.executable, "-c",
                "from ai_agent_network_watch import main; raise SystemExit(main())",
                "record", "--events", str(events), "--app", "audit-demo",
            ]
            run = subprocess.run(
                command, text=True, capture_output=True, timeout=10,
                input='\n{"kind":"heartbeat"}\n'
                      '{"kind":"tool_call","name":"inventory.read","outcome":"allowed"}\n'
                      '{"kind":"egress","url":"https://example.test/private","outcome":"blocked"}\n',
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            records = [json.loads(line) for line in events.read_text().splitlines()]
            self.assertEqual([row["kind"] for row in records], ["heartbeat", "tool_call", "egress"])
            self.assertEqual(records[-1]["target"], "example.test")
            run = subprocess.run(
                command, text=True, capture_output=True, timeout=10,
                input='{"kind":"heartbeat","prompt":"unused secret"}\n',
            )
            self.assertEqual(run.returncode, 2)
            self.assertIn("input line 1", run.stderr)
            self.assertNotIn("unused secret", run.stderr)

    def test_recorder_rejects_nonobject_and_invalid_json(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "audit.jsonl"
            audit = AuditAdapter(path, "audit-demo")
            for stream in ("[]\n", "{invalid\n"):
                with self.subTest(stream=stream), self.assertRaisesRegex(ValueError, "input line 1"):
                    record_stream(io.StringIO(stream), audit)
            self.assertFalse(path.exists())
