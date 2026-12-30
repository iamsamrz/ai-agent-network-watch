"""Loopback relay for a channel-scoped Slack incoming webhook."""
from argparse import ArgumentParser
from contextlib import closing
from hmac import compare_digest
from http.client import HTTPSConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import sqlite3
from urllib.parse import urlsplit

KEY = re.compile(r"recurrence-reminder:[0-9a-f]{64}")
WEBHOOK_PATH = re.compile(r"/services/[A-Za-z0-9]+/[A-Za-z0-9]+/[A-Za-z0-9]+")
INCIDENT_PATH = re.compile(r"/incidents/[1-9][0-9]{0,17}")


class NotPosted(Exception):
    """Slack definitely did not post the message, so it is safe to send again."""


def slack_text(value):
    """Escape Slack control characters and keep each field on one line."""
    value = " ".join(value.split())
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def slack_sender(url):
    address = urlsplit(url)
    if (address.scheme != "https" or address.netloc != "hooks.slack.com"
            or not WEBHOOK_PATH.fullmatch(address.path) or address.query or address.fragment):
        raise ValueError("Configure a channel-scoped Slack incoming webhook URL.")

    def send(payload):
        # Escaping keeps incident fields from creating mentions or links.
        message = {
            "text": (
                f'WhyFlagged staging reminder: {slack_text(payload["tool"])}\n'
                f'App: {slack_text(payload["app"])}\nReviewer: {slack_text(payload["reviewer"])}\n'
                f'Previous decision: {slack_text(payload["prior_decision"])}\n'
                f'Open private incident on the collector host: {payload["incident_url"]}\n'
                f'Reminder ID: {payload["id"]}'
            ),
            "mrkdwn": False, "unfurl_links": False, "unfurl_media": False,
        }
        with closing(HTTPSConnection("hooks.slack.com", timeout=2)) as client:
            try:
                client.connect()
            except OSError as error:
                raise NotPosted from error
            client.request("POST", address.path, json.dumps(message), {"Content-Type": "application/json"})
            with client.getresponse() as response:
                # A gateway error can hide a message that Slack did post.
                if response.status >= 400 and response.status not in (502, 504):
                    raise NotPosted
                return response.status == 200 and response.read(32).strip() == b"ok"

    return send


class Relay:
    def __init__(self, database, send):
        self.database = database
        self.send = send
        # Reminders name reviewers and decisions, so keep the file private.
        os.close(os.open(database, os.O_CREAT | os.O_RDWR, 0o600))
        os.chmod(database, 0o600)
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS slack_delivery (
                id TEXT PRIMARY KEY, payload TEXT NOT NULL, confirmed INTEGER NOT NULL DEFAULT 0
            )""")

    def deliver(self, payload):
        key = payload["id"]
        body = json.dumps(payload, sort_keys=True)
        with closing(sqlite3.connect(self.database)) as db, db:
            created = db.execute("INSERT OR IGNORE INTO slack_delivery(id, payload) VALUES (?, ?)",
                                 (key, body)).rowcount
            if not created:
                existing, confirmed = db.execute(
                    "SELECT payload, confirmed FROM slack_delivery WHERE id = ?", (key,)
                ).fetchone()
                if existing != body:
                    return 409
                return 204 if confirmed else 503
        # Commit the reservation before sending. Release it only when Slack
        # definitely did not post. If the outcome is unknown, leave it unconfirmed
        # for channel reconciliation and never post blindly.
        try:
            confirmed = self.send(payload)
        except NotPosted:
            with closing(sqlite3.connect(self.database)) as db, db:
                db.execute("DELETE FROM slack_delivery WHERE id = ? AND confirmed = 0", (key,))
            return 503
        except (OSError, HTTPException):
            confirmed = False
        if not confirmed:
            return 503
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE slack_delivery SET confirmed = 1 WHERE id = ?", (key,))
        return 204


class Handler(BaseHTTPRequestHandler):
    timeout = 5  # Drop connections that stop sending.

    def do_POST(self):
        if self.path != "/incidents":
            return self.finish_response(404)
        supplied = self.headers.get("Authorization", "").encode("latin-1")
        if not compare_digest(supplied, self.server.authorization):
            return self.finish_response(401)
        length = self.headers.get("Content-Length", "")
        if (not re.fullmatch(r"[1-9][0-9]{0,3}", length) or int(length) > 8192
                or self.headers.get("Transfer-Encoding")
                or self.headers.get_content_type() != "application/json"):
            return self.finish_response(400)
        try:
            payload = json.loads(self.rfile.read(int(length)))
            if not isinstance(payload, dict) or payload.get("type") != "unacknowledged_recurrence":
                return self.finish_response(400)
            required = ("id", "tool", "app", "reviewer", "prior_decision", "incident_url")
            if any(not isinstance(payload.get(key), str) for key in required):
                return self.finish_response(400)
            incident = urlsplit(payload["incident_url"])
            if (not KEY.fullmatch(payload["id"]) or payload["id"] != self.headers.get("Idempotency-Key")
                    or incident.scheme != "http" or not re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}", incident.netloc)
                    or not INCIDENT_PATH.fullmatch(incident.path) or incident.query or incident.fragment != "collector"):
                return self.finish_response(400)
        except (OSError, ValueError):
            return self.finish_response(400)
        try:
            status = self.server.relay.deliver(payload)
        except sqlite3.Error:
            status = 503
        self.finish_response(status)

    def finish_response(self, status):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()


def make_server(port, token, database, send):
    # A thread per connection stops an idle client from blocking reminders.
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.authorization = f"Bearer {token}".encode("ascii")
    server.relay = Relay(database, send)
    return server


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--db", required=True)
    args = parser.parse_args()
    token = os.environ.get("WHYFLAGGED_REMINDER_WEBHOOK_TOKEN", "")
    if not re.fullmatch(r"[!-~]{32,256}", token):
        parser.error("Configure WHYFLAGGED_REMINDER_WEBHOOK_TOKEN.")
    try:
        sender = slack_sender(os.environ.get("WHYFLAGGED_SLACK_WEBHOOK_URL", ""))
    except ValueError as error:
        parser.error(str(error))
    with make_server(args.port, token, args.db, sender) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
