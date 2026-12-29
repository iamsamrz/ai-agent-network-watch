"""Opt-in loopback delivery for unacknowledged recurring inventory exports."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from http.client import HTTPConnection, HTTPException
import json
import sqlite3
import sys
from threading import Event, Thread


REMINDER_DELAY = timedelta(minutes=5)
DUE = """FROM incident_recurrence AS c
    JOIN collected_event AS e ON e.id = c.incident_id
    JOIN incident_resolution AS p ON p.incident_id = c.prior_id
    LEFT JOIN incident_acknowledgement AS a ON a.incident_id = c.incident_id
    LEFT JOIN recurrence_reminder_delivery AS d ON d.incident_id = c.incident_id
    WHERE e.kind = 'tool_call' AND e.target = 'inventory.export'
      AND e.received_at <= ? AND a.incident_id IS NULL AND d.incident_id IS NULL"""


class RecurrenceReminders:
    def __init__(self, collector, port, token, monitor_url, reviewer):
        self.collector = collector
        self.port = port
        self.token = token
        self.monitor_url = monitor_url
        self.reviewer = reviewer
        self.stop = Event()
        self.worker = Thread(target=self.run, name="recurrence-reminders")
        with closing(collector.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS recurrence_reminder_delivery (
                incident_id INTEGER PRIMARY KEY REFERENCES collected_event(id) ON DELETE CASCADE
            )""")

            db.execute("""CREATE TABLE IF NOT EXISTS recurrence_reminder_attempt (
                incident_id INTEGER PRIMARY KEY REFERENCES collected_event(id) ON DELETE CASCADE,
                attempted_at TEXT NOT NULL
            )""")

    def add_history(self, events):
        eligible = [event for event in events if event["prior_incident_id"] is not None
                    and event["kind"] == "tool_call" and event["target"] == "inventory.export"]
        if not eligible:
            return
        ids = ",".join("?" for _ in eligible)
        with closing(self.collector.connect()) as db:
            history = {row["incident_id"]: row for row in db.execute(f"""
                SELECT c.incident_id, t.attempted_at, a.incident_id IS NOT NULL AS acknowledged,
                       d.incident_id IS NOT NULL AS delivered
                FROM incident_recurrence c
                LEFT JOIN recurrence_reminder_attempt t ON t.incident_id = c.incident_id
                LEFT JOIN recurrence_reminder_delivery d ON d.incident_id = c.incident_id
                LEFT JOIN incident_acknowledgement a ON a.incident_id = c.incident_id
                WHERE c.incident_id IN ({ids})
                """, [event["id"] for event in eligible])}
        for event in eligible:
            row = history.get(event["id"])
            if row is None:
                continue
            state = "Waiting"
            if row["delivered"]:
                state = "Delivered"
            elif row["acknowledged"]:
                state = "Cancelled"
            elif row["attempted_at"]:
                state = "Retrying"
            event["reminder"] = {
                "state": state,
                "deadline": (datetime.fromisoformat(event["received_at"]) + REMINDER_DELAY).isoformat(),
                "last_attempt": row["attempted_at"],
            }

    def __enter__(self):
        self.worker.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.worker.join()

    def run(self):
        while not self.stop.is_set():
            try:
                self.flush()
            except sqlite3.Error:
                print("WhyFlagged reminder storage unavailable. Retrying.", file=sys.stderr)
            self.stop.wait(5)

    def flush(self, now=None):
        cutoff = ((now or datetime.now(timezone.utc)) - REMINDER_DELAY).isoformat()
        with closing(self.collector.connect()) as db:
            ids = db.execute("SELECT e.id " + DUE + " ORDER BY e.id", (cutoff,)).fetchall()
        for item in ids:
            if self.stop.is_set():
                break
            with closing(self.collector.connect()) as db, db:
                # Order acknowledgement and delivery using the same database writer lock.
                db.execute("BEGIN IMMEDIATE")
                row = db.execute("""SELECT e.id, e.app, e.event_id, c.prior_id,
                    p.resolution_reason, p.evidence_id """ + DUE + " AND e.id = ?",
                    (cutoff, item["id"])).fetchone()
                if row is None:
                    continue
                attempted_at = (now or datetime.now(timezone.utc)).isoformat()
                db.execute("""INSERT INTO recurrence_reminder_attempt VALUES (?, ?)
                    ON CONFLICT(incident_id) DO UPDATE SET attempted_at = excluded.attempted_at""",
                    (row["id"], attempted_at))
                if self.deliver(row):
                    db.execute("INSERT INTO recurrence_reminder_delivery VALUES (?)", (row["id"],))

    def deliver(self, row):
        identity = json.dumps([row["app"], row["event_id"]]).encode()
        key = "recurrence-reminder:" + sha256(identity).hexdigest()
        payload = {
            "id": key,
            "type": "unacknowledged_recurrence",
            "app": row["app"],
            "tool": "inventory.export",
            "reviewer": self.reviewer,
            "prior_incident_id": row["prior_id"],
            "prior_decision": row["resolution_reason"],
            "evidence_url": f'{self.monitor_url}/api/collector/incidents/{row["evidence_id"]}.json',
            "incident_url": f'{self.monitor_url}/incidents/{row["id"]}#collector',
            "report_url": f'{self.monitor_url}/api/collector/incidents/{row["id"]}.json',
        }
        try:
            with closing(HTTPConnection("127.0.0.1", self.port, timeout=2)) as client:
                client.request("POST", "/incidents", json.dumps(payload), {
                    "Authorization": f"Bearer {self.token}",
                    "Content-Type": "application/json",
                    "Idempotency-Key": key,
                })
                with client.getresponse() as response:
                    return 200 <= response.status < 300
        except (OSError, HTTPException):
            return False
