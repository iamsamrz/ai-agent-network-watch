"""Store authenticated audit metadata and export request timelines."""
from contextlib import closing
from datetime import datetime, timezone
from hmac import compare_digest
from html import escape
import json
import re
import sqlite3

from ai_agent_network_watch import decision_code, validate_policy


IDENTIFIER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,95}")
TARGET = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,253}")
KINDS = {"tool_call", "egress", "guardrail"}


class Collector:
    def __init__(self, database, policy, tokens):
        if not isinstance(tokens, dict) or tokens.keys() != policy.keys():
            raise ValueError("collector needs one token per policy app")
        if any(not isinstance(token, str) or not re.fullmatch(r"[!-~]{32,256}", token)
               for token in tokens.values()) or len(set(tokens.values())) != len(tokens):
            raise ValueError("collector tokens must be distinct and contain 32–256 printable ASCII characters")
        self.database, self.policy, self.tokens = database, policy, tokens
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
                    UNIQUE(app, event_id)
                );
                CREATE INDEX IF NOT EXISTS collected_request
                    ON collected_event(app, request_id, id);
            """)

    def connect(self):
        db = sqlite3.connect(self.database)
        db.row_factory = sqlite3.Row
        return db

    def authorized(self, app, authorization):
        token = self.tokens.get(app)
        return token is not None and compare_digest(
            authorization.encode("utf-8"), f"Bearer {token}".encode("ascii")
        )

    def record(self, event):
        fields = ("app", "event_id", "request_id", "kind", "target", "outcome")
        if any(not isinstance(event.get(key), str) for key in fields):
            raise ValueError("event fields must be strings")
        app, event_id, request_id, kind, target, outcome = (event[key] for key in fields)
        if event.keys() != {*fields, "version"} or type(event["version"]) is not int or event["version"] != 1:
            raise ValueError("expected the version 1 event fields")
        if not all(IDENTIFIER.fullmatch(value) for value in (event_id, request_id)):
            raise ValueError("invalid event or request ID")
        if kind not in KINDS or outcome not in {"allowed", "blocked"} or not TARGET.fullmatch(target):
            raise ValueError("invalid kind, outcome, or metadata target")
        finding = decision_code(kind, target, outcome, self.policy[app])
        now = datetime.now(timezone.utc).isoformat()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute(
                "SELECT * FROM collected_event WHERE app = ? AND event_id = ?", (app, event_id)
            ).fetchone()
            if existing is not None:
                if any(existing[key] != event[key] for key in fields):
                    raise ValueError("event ID already belongs to different metadata")
                return dict(existing), False
            cursor = db.execute(
                """INSERT INTO collected_event(app, event_id, request_id, kind, target, outcome, received_at, finding)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (app, event_id, request_id, kind, target, outcome, now, finding),
            )
            row = db.execute("SELECT * FROM collected_event WHERE id = ?", (cursor.lastrowid,)).fetchone()
            return dict(row), True

    def timeline(self):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                "SELECT * FROM collected_event ORDER BY id DESC LIMIT 100"
            )]

    def compare_policy(self, proposed):
        validate_policy(proposed)
        if proposed.keys() != self.policy.keys():
            raise ValueError("Proposed policy must cover the same apps as the active collector policy")
        events = self.timeline()
        changes = {"new": [], "cleared": [], "unchanged": []}
        for event in events:
            def finding(policy):
                return decision_code(event["kind"], event["target"], event["outcome"], policy[event["app"]])

            current = finding(self.policy)
            candidate = finding(proposed)
            if current is None and candidate is None:
                continue
            category = "unchanged" if current and candidate else "new" if candidate else "cleared"
            changes[category].append({
                **event, "current_finding": current, "proposed_finding": candidate,
            })
        return {"evaluated": len(events), **changes}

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
            return {"incident": dict(incident), "timeline": [dict(row) for row in rows]}


def markdown(report):
    incident = report["incident"]
    lines = [
        f'# Collector incident {incident["id"]}', "",
        f'Finding: `{incident["finding"]}`', "",
        "| Received (UTC) | App | Request | Kind | Target | Outcome | Finding |",
        "|---|---|---|---|---|---|---|",
    ]
    fields = ("received_at", "app", "request_id", "kind", "target", "outcome", "finding")
    lines.extend("| " + " | ".join(
        "`" + escape(str(row[key] or "—")) + "`" for key in fields
    ) + " |" for row in report["timeline"])
    return "\n".join(lines) + "\n"
