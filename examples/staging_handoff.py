"""Deliver staging incidents to a loopback webhook with durable retry."""
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
import sqlite3


class HandoffOutbox:
    """Keep one pending or delivered notification per collector event."""

    def __init__(self, database, port, token):
        self.database = database
        self.port = port
        self.token = token
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS handoff (
                id TEXT PRIMARY KEY, payload TEXT NOT NULL,
                delivered INTEGER NOT NULL DEFAULT 0
            )""")

    def enqueue(self, report, report_url):
        incident = report["incident"]
        key = f'{incident["app"]}:{incident["event_id"]}'
        payload = json.dumps({
            "id": key,
            "app": incident["app"],
            "tool": incident["target"],
            "finding": incident["finding"],
            "reason": report["reason"],
            "next_step": report["next_step"],
            "report_url": report_url,
        }, sort_keys=True)
        with closing(sqlite3.connect(self.database)) as db, db:
            return db.execute(
                "INSERT OR IGNORE INTO handoff (id, payload) VALUES (?, ?)", (key, payload)
            ).rowcount == 1

    def flush(self):
        """Try each pending staging notification once. Retry on the next flush."""
        with closing(sqlite3.connect(self.database)) as db, db:
            rows = db.execute("SELECT id, payload FROM handoff WHERE delivered = 0").fetchall()
            for key, payload in rows:
                with closing(HTTPConnection("127.0.0.1", self.port, timeout=2)) as client:
                    try:
                        client.request("POST", "/incidents", payload, {
                            "Authorization": f"Bearer {self.token}",
                            "Content-Type": "application/json",
                            "Idempotency-Key": key,
                        })
                        with client.getresponse() as response:
                            if 200 <= response.status < 300:
                                db.execute("UPDATE handoff SET delivered = 1 WHERE id = ?", (key,))
                    except (OSError, HTTPException):
                        continue
            return db.execute("SELECT COUNT(*) FROM handoff WHERE delivered = 0").fetchone()[0]
