"""Poll local audit snapshots and persist incident transitions."""
from contextlib import closing
from datetime import datetime, timezone
import json
import sqlite3
from threading import Event, Thread

from ai_agent_network_watch import evaluate, read_policy, render_report, timestamp


class IncidentStore:
    def __init__(self, path, source):
        self.path = path
        self.source = source
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS incident (
                    id INTEGER PRIMARY KEY,
                    source TEXT NOT NULL,
                    app TEXT NOT NULL,
                    code TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    opened_at TEXT NOT NULL,
                    cleared_at TEXT
                );
                CREATE UNIQUE INDEX IF NOT EXISTS incident_active
                    ON incident(source, app, code, outcome) WHERE cleared_at IS NULL;
                CREATE INDEX IF NOT EXISTS incident_history ON incident(source, id);
            """)

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def reconcile(self, findings, now):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            active = {
                (row["app"], row["code"], row["outcome"]): row["id"]
                for row in db.execute(
                    "SELECT id, app, code, outcome FROM incident "
                    "WHERE source = ? AND cleared_at IS NULL", (self.source,)
                )
            }
            db.executemany(
                "INSERT INTO incident(source, app, code, outcome, opened_at) VALUES (?, ?, ?, ?, ?)",
                [(self.source, *finding, now) for finding in sorted(findings - active.keys())],
            )
            db.executemany(
                "UPDATE incident SET cleared_at = ? WHERE id = ?",
                [(now, active[finding]) for finding in active.keys() - findings],
            )

    def snapshot(self):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            active = db.execute(
                "SELECT count(*) FROM incident WHERE source = ? AND cleared_at IS NULL",
                (self.source,),
            ).fetchone()[0]
            rows = db.execute(
                "SELECT id, app, code, outcome, opened_at, cleared_at FROM incident "
                "WHERE source = ? ORDER BY cleared_at IS NOT NULL, id DESC LIMIT 100",
                (self.source,),
            )
            return {"active": active, "incidents": [dict(row) for row in rows]}

    def export(self, incident_id):
        with closing(self.connect()) as db:
            row = db.execute(
                "SELECT app, code, outcome, opened_at, cleared_at FROM incident "
                "WHERE source = ? AND id = ?", (self.source, incident_id),
            ).fetchone()
        if row is None:
            return None
        opened, cleared = row["opened_at"], row["cleared_at"]
        lifecycle = f"Opened: {opened}\n\n" + (
            f"Cleared: {cleared}\n" if cleared else "Status: Open\n"
        )
        report = render_report({(row["app"], row["code"], row["outcome"])}, timestamp(opened))
        return f"# Incident {incident_id}\n\n{lifecycle}\n{report}"


class LiveMonitor:
    def __init__(self, events, policy, database, interval):
        self.events = events.resolve()
        self.policy = policy.resolve()
        self.interval = interval
        self.store = IncidentStore(database, json.dumps([str(self.events), str(self.policy)]))
        self.status = (None, None)
        self.stop = Event()
        self.worker = Thread(target=self.run)

    def __enter__(self):
        self.worker.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.worker.join()

    def poll(self, now):
        try:
            findings = evaluate(self.events, read_policy(self.policy), now)
            checked_at = now.isoformat()
            self.store.reconcile(findings, checked_at)
        except (OSError, ValueError, sqlite3.Error) as error:
            self.status = (self.status[0], str(error))
        else:
            self.status = (checked_at, None)

    def run(self):
        while not self.stop.is_set():
            self.poll(datetime.now(timezone.utc))
            self.stop.wait(self.interval)

    def snapshot(self):
        updated, error = self.status
        return {
            **self.store.snapshot(),
            "updated": updated,
            "error": error,
            "interval": self.interval,
        }
