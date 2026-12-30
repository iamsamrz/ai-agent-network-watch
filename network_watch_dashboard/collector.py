"""Store authenticated audit metadata and export request timelines."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
from hmac import compare_digest
from html import escape
import json
import re
import sqlite3
from collections import Counter
from threading import Event, Lock, Thread
from urllib.parse import urlsplit

from ai_agent_network_watch import decision_code, timestamp, validate_policy
from network_watch_adapter import IDENTIFIER, TARGET


# Remote clocks drift. Accept a small lead instead of stalling the sender's queue.
MAX_CLOCK_LEAD = timedelta(minutes=5)
KINDS = {"tool_call", "egress", "guardrail"}


DEFAULT_RETENTION_SECONDS = 30 * 24 * 60 * 60


class Collector:
    def __init__(self, database, policy, tokens, retention_seconds=DEFAULT_RETENTION_SECONDS):
        if type(retention_seconds) is not int or not 1 <= retention_seconds <= 365 * 24 * 60 * 60:
            raise ValueError("collector retention must be between 1 second and 365 days")
        self.retention = timedelta(seconds=retention_seconds)
        self.cleanup_interval = min(retention_seconds, 30)
        self.stop_cleanup = Event()
        self.cleanup_worker = Thread(target=self.cleanup_loop, name="collector-retention")
        if not isinstance(tokens, dict) or tokens.keys() != policy.keys():
            raise ValueError("collector needs a token for each policy app")
        # An app has one token, or two while the old one is being replaced.
        tokens = {app: [value] if isinstance(value, str) else value for app, value in tokens.items()}
        if any(not isinstance(value, list) or not 1 <= len(value) <= 2 for value in tokens.values()):
            raise ValueError("collector needs one token per app, or a list of two while replacing one")
        every = [token for value in tokens.values() for token in value]
        if (any(not isinstance(token, str) or not re.fullmatch(r"[!-~]{32,256}", token) for token in every)
                or len(set(every)) != len(every)):
            raise ValueError("collector tokens must be distinct and contain 32–256 printable ASCII characters")
        self.database, self.policy, self.tokens = database, policy, tokens
        self.dropped = Counter()
        self.metrics_lock = Lock()
        with closing(self.connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS collected_event (
                    id INTEGER PRIMARY KEY,
                    app TEXT NOT NULL,
                    event_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    target TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    received_at TEXT NOT NULL,
                    finding TEXT,
                    sent_at TEXT,
                    UNIQUE(app, event_id)
                );
                CREATE INDEX IF NOT EXISTS collected_request
                    ON collected_event(app, request_id, id);
                CREATE INDEX IF NOT EXISTS collected_app_history ON collected_event(app, id);
                CREATE INDEX IF NOT EXISTS collected_receipt ON collected_event(received_at);
                CREATE TABLE IF NOT EXISTS incident_acknowledgement (
                    incident_id INTEGER PRIMARY KEY REFERENCES collected_event(id) ON DELETE CASCADE,
                    acknowledged_by TEXT NOT NULL,
                    acknowledged_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS incident_resolution (
                    incident_id INTEGER PRIMARY KEY REFERENCES collected_event(id) ON DELETE CASCADE,
                    resolved_by TEXT NOT NULL,
                    resolved_at TEXT NOT NULL,
                    resolution_reason TEXT NOT NULL,
                    evidence_id INTEGER NOT NULL,
                    evidence_received_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS incident_recurrence (
                    incident_id INTEGER PRIMARY KEY REFERENCES collected_event(id) ON DELETE CASCADE,
                    prior_id INTEGER NOT NULL REFERENCES incident_resolution(incident_id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS recurrence_by_prior ON incident_recurrence(prior_id);
                CREATE INDEX IF NOT EXISTS collected_finding_identity
                    ON collected_event(app, kind, target, finding) WHERE finding IS NOT NULL;
                CREATE TABLE IF NOT EXISTS collector_totals (
                    app TEXT PRIMARY KEY,
                    events INTEGER NOT NULL,
                    alerts INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS collector_sequence (
                    name TEXT PRIMARY KEY,
                    last_id INTEGER NOT NULL
                );
            """)
            db.execute("BEGIN IMMEDIATE")
            if "sent_at" not in {row["name"] for row in db.execute("PRAGMA table_info(collected_event)")}:
                db.execute("ALTER TABLE collected_event ADD COLUMN sent_at TEXT")
            db.execute("""
                INSERT OR IGNORE INTO collector_totals(app, events, alerts)
                SELECT app, count(*), count(finding) FROM collected_event GROUP BY app
            """)
            db.execute("""
                INSERT OR IGNORE INTO collector_sequence(name, last_id)
                SELECT 'events', coalesce(max(id), 0) FROM collected_event
            """)

    def __enter__(self):
        self.prune()
        self.cleanup_worker.start()
        return self

    def __exit__(self, *exc):
        self.stop_cleanup.set()
        self.cleanup_worker.join()

    def cleanup_loop(self):
        while not self.stop_cleanup.wait(self.cleanup_interval):
            try:
                self.prune()
            except sqlite3.Error:
                self.note_drop("cleanup_failed")

    def prune(self, now=None):
        cutoff = ((now or datetime.now(timezone.utc)) - self.retention).isoformat()
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA secure_delete = ON")
            return db.execute("DELETE FROM collected_event WHERE received_at < ?", (cutoff,)).rowcount


    def connect(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        return db

    def authorized(self, app, authorization):
        supplied = authorization.encode("utf-8")
        # Compare every token so timing does not show which one matched.
        return any([compare_digest(supplied, f"Bearer {token}".encode("ascii"))
                    for token in self.tokens.get(app, ())])

    def record(self, event):
        fields = ("app", "event_id", "request_id", "kind", "target", "outcome")
        if any(not isinstance(event.get(key), str) for key in fields):
            raise ValueError("event fields must be strings")
        app, event_id, request_id, kind, target, outcome = (event[key] for key in fields)
        required = {*fields, "version"}
        if (event.keys() - {"sent_at", "context"} != required
                or type(event["version"]) is not int or event["version"] != 1):
            raise ValueError("expected the version 1 event fields")
        if not all(IDENTIFIER.fullmatch(value) for value in (event_id, request_id)):
            raise ValueError("invalid event or request ID")
        if "context" in event and not isinstance(event["context"], dict):
            raise ValueError("context must be an object")
        if kind == "egress" and "://" in target:
            try:
                url = urlsplit(target)
                target = (url.hostname or "").rstrip(".") if url.scheme in {"http", "https"} else ""
            except ValueError:
                raise ValueError("invalid network destination") from None
        if kind not in KINDS or outcome not in {"allowed", "blocked"} or not TARGET.fullmatch(target):
            raise ValueError("invalid kind, outcome, or metadata target")
        finding = decision_code(kind, target, outcome, self.policy[app])
        now = datetime.now(timezone.utc)
        try:
            sent_at = timestamp(event["sent_at"]).astimezone(timezone.utc) if "sent_at" in event else None
        except (ValueError, OverflowError):
            raise ValueError("sent_at must be a valid timestamp with a time zone") from None
        if sent_at is not None and sent_at > now + MAX_CLOCK_LEAD:
            raise ValueError("sent_at cannot be more than 5 minutes in the future")
        sent_at = sent_at.isoformat() if sent_at is not None else None
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM collected_event WHERE app = ? AND event_id = ?", (app, event_id)
            ).fetchone()
            if existing is not None:
                if (existing["sent_at"] != sent_at or existing["target"] != target
                        or any(existing[key] != event[key] for key in fields if key != "target")):
                    raise ValueError("event ID already belongs to different metadata")
                return dict(existing), False
            db.execute("UPDATE collector_sequence SET last_id = last_id + 1 WHERE name = 'events'")
            incident_id = db.execute(
                "SELECT last_id FROM collector_sequence WHERE name = 'events'"
            ).fetchone()[0]
            db.execute(
                """INSERT INTO collected_event(id, app, event_id, request_id, kind, target, outcome, received_at, finding, sent_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (incident_id, app, event_id, request_id, kind, target, outcome, now.isoformat(), finding, sent_at),
            )
            if finding is not None:
                db.execute("""INSERT INTO incident_recurrence (incident_id, prior_id)
                    SELECT ?, p.id FROM collected_event p
                    JOIN incident_resolution r ON r.incident_id = p.id
                    WHERE p.app = ? AND p.kind = ? AND p.target = ? AND p.finding = ?
                      AND r.resolved_at < ?
                    ORDER BY r.resolved_at DESC, p.id DESC LIMIT 1""",
                    (incident_id, app, kind, target, finding, sent_at or now.isoformat()))
            db.execute("""
                INSERT INTO collector_totals(app, events, alerts) VALUES (?, 1, ?)
                ON CONFLICT(app) DO UPDATE SET events = events + 1, alerts = alerts + excluded.alerts
            """, (app, int(finding is not None)))
            row = db.execute("SELECT * FROM collected_event WHERE id = ?", (incident_id,)).fetchone()
            return dict(row), True

    def note_drop(self, reason):
        with self.metrics_lock:
            self.dropped[reason] += 1

    def metrics(self, now):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            summaries = {row["app"]: row for row in db.execute("""
                SELECT app, events, alerts FROM collector_totals
            """)}
            latest = {row["app"]: row for row in db.execute(
                "SELECT app, received_at, sent_at FROM collected_event WHERE id IN "
                "(SELECT max(id) FROM collected_event GROUP BY app)"
            )}
        with self.metrics_lock:
            drops = self.dropped.copy()

        def label(value):
            return '"' + value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'

        series = {
            "events_total": ("counter", "Unique accepted events.", []),
            "alerts_total": ("counter", "Unique accepted events with a policy finding.", []),
            "last_seen_timestamp_seconds": ("gauge", "Last event receipt time, or zero if never seen.", []),
            "event_lag_seconds": ("gauge", "Receipt minus producer send time for the latest event, when supplied.", []),
            "app_stale": ("gauge", "One when no event was seen within the configured app interval.", []),
            "retention_errors_total": ("counter", "Failed scheduled retention sweeps since collector start.", []),
            "dropped_events_total": ("counter", "Rejected intake requests since collector start.", []),
        }
        for app, rule in sorted(self.policy.items()):
            summary = summaries.get(app)
            event = latest.get(app)
            received = timestamp(event["received_at"]) if event else None
            samples = {
                "events_total": summary["events"] if summary else 0,
                "alerts_total": summary["alerts"] if summary else 0,
                "last_seen_timestamp_seconds": received.timestamp() if received else 0,
                "app_stale": int(received is None or (now - received).total_seconds() > rule["heartbeat_seconds"]),
            }
            if event and event["sent_at"] is not None:
                samples["event_lag_seconds"] = max(
                    0.0, (received - timestamp(event["sent_at"])).total_seconds())
            for name, value in samples.items():
                series[name][2].append(f'{{app={label(app)}}} {value}')
        series["retention_errors_total"][2].append(f' {drops["cleanup_failed"]}')
        for reason in ("malformed", "unauthorized", "invalid", "unavailable"):
            series["dropped_events_total"][2].append(f'{{reason={label(reason)}}} {drops[reason]}')

        lines = []
        for name, (kind, help_text, samples) in series.items():
            metric = f"watch_collector_{name}"
            lines.extend((f"# HELP {metric} {help_text}", f"# TYPE {metric} {kind}"))
            lines.extend(f"{metric}{sample}" for sample in samples)
        return "\n".join(lines) + "\n"

    def acknowledge(self, incident_id, username):
        with closing(self.connect()) as db, db:
            db.execute("""INSERT OR IGNORE INTO incident_acknowledgement
                SELECT id, ?, ? FROM collected_event WHERE id = ? AND finding IS NOT NULL""",
                (username, datetime.now(timezone.utc).isoformat(), incident_id))
            row = db.execute(
                "SELECT acknowledged_by, acknowledged_at FROM incident_acknowledgement WHERE incident_id = ?",
                (incident_id,),
            ).fetchone()
            return dict(row) if row else None

    def resolve(self, incident_id, username, reason, evidence_id):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            incident = db.execute(
                "SELECT * FROM collected_event WHERE id = ? AND finding IS NOT NULL",
                (incident_id,),
            ).fetchone()
            if incident is None:
                return None
            recorded = db.execute("SELECT * FROM incident_resolution WHERE incident_id = ?", (incident_id,)).fetchone()
            if recorded:
                return dict(recorded)
            if not db.execute("SELECT 1 FROM incident_acknowledgement WHERE incident_id = ?", (incident_id,)).fetchone():
                raise ValueError("Acknowledge the incident before resolving it.")
            evidence = db.execute("""SELECT id, received_at FROM collected_event
                WHERE id = ? AND id > ? AND app = ? AND kind = ? AND target = ?
                AND finding = ? AND outcome = 'blocked'""",
                (evidence_id, incident_id, incident["app"], incident["kind"], incident["target"], incident["finding"]),
            ).fetchone()
            if evidence is None:
                raise ValueError("Choose a newer blocked event for the same app, action, and finding.")
            db.execute("INSERT INTO incident_resolution VALUES (?, ?, ?, ?, ?, ?)",
                       (incident_id, username, datetime.now(timezone.utc).isoformat(), reason,
                        evidence["id"], evidence["received_at"]))
            return dict(db.execute("SELECT * FROM incident_resolution WHERE incident_id = ?", (incident_id,)).fetchone())

    def timeline(self, *, private=False, incident_id=None):
        query = "SELECT * FROM collected_event ORDER BY id DESC LIMIT 100"
        if private:
            query = """SELECT e.*, a.acknowledged_by, a.acknowledged_at,
                r.resolved_by, r.resolved_at, r.resolution_reason, r.evidence_id, r.evidence_received_at,
                c.prior_id AS prior_incident_id, p.resolved_at AS prior_resolved_at,
                p.resolution_reason AS prior_resolution_reason, p.evidence_id AS prior_evidence_id,
                (SELECT count(*) FROM incident_recurrence n WHERE n.prior_id = e.id) AS recurrence_count
                FROM collected_event e
                LEFT JOIN incident_acknowledgement a ON a.incident_id = e.id
                LEFT JOIN incident_resolution r ON r.incident_id = e.id
                LEFT JOIN incident_recurrence c ON c.incident_id = e.id
                LEFT JOIN incident_resolution p ON p.incident_id = c.prior_id
                """
            if incident_id is not None:
                query += " WHERE e.id = ? AND e.finding IS NOT NULL"
            else:
                query += " ORDER BY e.id DESC LIMIT 100"
        params = (incident_id,) if private and incident_id is not None else ()
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(query, params)]

    def incident_findings(self, app, start, end):
        with closing(self.connect()) as db:
            rows = db.execute(
                """SELECT * FROM collected_event
                WHERE app = ? AND finding IS NOT NULL
                  AND COALESCE(sent_at, received_at) BETWEEN ? AND ?
                ORDER BY COALESCE(sent_at, received_at), id LIMIT 1001""",
                (app, start.isoformat(), end.isoformat()),
            ).fetchall()
        if len(rows) > 1000:
            raise ValueError("More than 1,000 alerts match the incident window")
        return rows

    def review_events(self, app, start, end):
        clauses = []
        parameters = []
        for value, clause in ((app, "app = ?"), (start, "received_at >= ?"), (end, "received_at < ?")):
            if value is not None:
                clauses.append(clause)
                parameters.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with closing(self.connect()) as db:
            rows = db.execute(
                "SELECT * FROM collected_event" + where + " ORDER BY received_at DESC, id DESC LIMIT 10001",
                parameters,
            ).fetchall()
        if len(rows) > 10_000:
            raise ValueError("More than 10,000 events match. Narrow the app or time range.")
        return rows

    def compare_policy(self, proposed, *, app=None, start=None, end=None):
        validate_policy(proposed)
        if proposed.keys() != self.policy.keys():
            raise ValueError("Proposed policy must cover the same apps as the active collector policy")
        if app is not None and app not in self.policy:
            raise ValueError("Select an app from the active policy")

        def utc(value):
            try:
                return timestamp(value).astimezone(timezone.utc).isoformat() if value is not None else None
            except (ValueError, OverflowError):
                raise ValueError("Use valid time bounds with a time zone") from None

        start, end = utc(start), utc(end)
        if start is not None and end is not None and start >= end:
            raise ValueError("From must be earlier than To")

        events = self.review_events(app, start, end)
        changes = {"new": [], "cleared": [], "unchanged": []}
        for event in events:
            def finding(policy):
                rule = policy.get(event["app"])
                if rule is None:
                    return "UNKNOWN_APP"
                return decision_code(event["kind"], event["target"], event["outcome"], rule)

            current = finding(self.policy)
            candidate = finding(proposed)
            if current is None and candidate is None:
                continue
            category = "unchanged" if current and candidate else "new" if candidate else "cleared"
            changes[category].append({
                **event, "current_finding": current, "proposed_finding": candidate,
            })
        return {
            "version": 1,
            "filters": {"app": app, "start": start, "end": end, "time_field": "received_at"},
            "evaluated": len(events),
            "current_policy": self.policy,
            "proposed_policy": proposed,
            **changes,
        }

    def incident(self, incident_id):
        with closing(self.connect()) as db:
            incident = db.execute(
                "SELECT * FROM collected_event WHERE id = ? AND finding IS NOT NULL", (incident_id,)
            ).fetchone()
            if incident is None:
                return None
            rows = db.execute(
                "SELECT * FROM collected_event WHERE app = ? AND request_id = ? ORDER BY id",
                (incident["app"], incident["request_id"]),
            )
            report = {"incident": dict(incident), "timeline": [dict(row) for row in rows]}
            if incident["finding"] == "TOOL_OUTSIDE_POLICY":
                report.update(
                    reason=f'{incident["target"]} is outside the tool allowlist for {incident["app"]}.',
                    next_step="Ask the app owner whether this tool is needed. Keep it outside the allowlist until it is reviewed and approved.",
                )
            return report


def markdown(report):
    incident = report["incident"]
    lines = [
        f'# Collector incident {incident["id"]}', "",
        f'Finding: `{incident["finding"]}`', "",
        "| Received (UTC) | App | Request | Kind | Target | Outcome | Finding |",
        "|---|---|---|---|---|---|---|",
    ]
    if "reason" in report:
        lines[4:4] = [
            f'**Why flagged:** {escape(report["reason"])}', "",
            f'**What to check next:** {report["next_step"]}', "",
        ]
    fields = ("received_at", "app", "request_id", "kind", "target", "outcome", "finding")
    lines.extend("| " + " | ".join(
        "`" + escape(str(row[key] or "—")) + "`" for key in fields
    ) + " |" for row in report["timeline"])
    return "\n".join(lines) + "\n"
