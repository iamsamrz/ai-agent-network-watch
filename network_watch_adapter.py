"""Record decision metadata for the AI Agent Network Watch dashboard."""
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
from math import isfinite
import os
import re
import sqlite3
import ssl
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from time import sleep
from typing import Optional
from urllib.parse import urlsplit
from uuid import uuid4


IDENTIFIER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,95}")
TARGET = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,253}")
HOSTNAME = re.compile(r"(?=.{1,253}$)[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*")


def _hostname(url):
    if not isinstance(url, str):
        raise ValueError("network destination must be an HTTP(S) URL")
    try:
        parsed = urlsplit(url)
    except ValueError:
        raise ValueError("network destination must be an HTTP(S) URL with a hostname") from None
    hostname = (parsed.hostname or "").rstrip(".")
    if parsed.scheme not in ("http", "https") or not hostname:
        raise ValueError("network destination must be an HTTP(S) URL with a hostname")
    return hostname


class AuditAdapter:
    """Publish bounded JSONL snapshots for a single app and writer."""

    def __init__(self, path, app, *, max_events=500, retention_seconds=300):
        if not isinstance(app, str) or not app.strip():
            raise ValueError("app must be a nonempty name")
        if type(max_events) is not int or max_events < 1:
            raise ValueError("max_events must be a positive integer")
        if type(retention_seconds) is not int or retention_seconds < 1:
            raise ValueError("retention_seconds must be a positive integer")
        self.path = Path(path).absolute()
        self.app = app
        self.max_events = max_events
        self.retention = timedelta(seconds=retention_seconds)
        self.lock = Lock()
        self.events = []
        self.last_heartbeat = None

    def heartbeat(self):
        """Refresh the heartbeat and remove expired decision records."""
        self._record("heartbeat")

    def tool_call(self, name, *, outcome):
        """Record the app's tool decision without invoking the tool."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("tool name must be nonempty")
        self._decision("tool_call", name, outcome)

    def network_request(self, url, *, outcome):
        """Record the destination hostname, without storing the full URL."""
        self._decision("egress", _hostname(url), outcome)

    def _decision(self, kind, target, outcome):
        if outcome not in ("allowed", "blocked"):
            raise ValueError("outcome must be allowed or blocked")
        self._record(kind, target=target, outcome=outcome)

    def _record(self, kind, **fields):
        with self.lock:
            now = datetime.now(timezone.utc)
            event = {"timestamp": now.isoformat(), "app": self.app, "kind": kind, **fields}
            cutoff = now - self.retention
            decisions = [(at, record) for at, record in self.events if at >= cutoff]
            heartbeat = self.last_heartbeat
            if kind == "heartbeat":
                heartbeat = event
            else:
                decisions.append((now, event))
            decisions = decisions[-self.max_events:]
            records = [heartbeat] if heartbeat else []
            records.extend(record for _, record in decisions)
            self._publish(records)
            self.events = decisions
            self.last_heartbeat = heartbeat

    def _publish(self, records):
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.path.parent, delete=False,
        ) as stream:
            temporary = Path(stream.name)
            try:
                for record in records:
                    stream.write(json.dumps(record) + "\n")
                stream.close()
                temporary.replace(self.path)
            finally:
                temporary.unlink(missing_ok=True)



class QueueFullError(RuntimeError):
    """A new event could not be queued without losing earlier events."""


class DeliveryRejectedError(RuntimeError):
    """The collector rejected the oldest event, which remains queued."""

    def __init__(self, status, event_id):
        self.status = status
        self.event_id = event_id
        super().__init__(f"collector returned HTTP {status} for queued event {event_id}")


@dataclass(frozen=True)
class DeliveryResult:
    acknowledged: int
    pending: int
    # Why delivery stopped early: "network", "tls" or "server". None if it did not.
    failure: Optional[str] = field(default=None, compare=False)


def _refuse_encrypted_key():
    # Without this, OpenSSL would stop and ask for a passphrase on the terminal.
    raise ValueError("client_key must not need a passphrase")


class HTTPAuditAdapter:
    """Queue metadata to SQLite and explicitly drain it to a collector.

    Plain HTTP is limited to 127.0.0.1. Other machines need an https:// URL, and
    the collector's certificate and hostname are always checked.
    """

    def __init__(self, path, app, token, *, collector_url="http://127.0.0.1:8765",
                 max_events=10_000, max_attempts=3, timeout=2.0, retry_delay=0.25,
                 ca_file=None, client_cert=None, client_key=None):
        if not isinstance(app, str) or not app.strip() or len(app) > 128:
            raise ValueError("app must be a nonempty name of at most 128 characters")
        if not isinstance(token, str) or not re.fullmatch(r"[!-~]{32,256}", token):
            raise ValueError("token must contain 32 to 256 printable ASCII characters")
        self.secure, self.host, self.port = self._endpoint(collector_url)
        if not self.secure and (ca_file or client_cert or client_key):
            raise ValueError("certificate options need an https:// collector URL")
        if (client_cert is None) != (client_key is None):
            raise ValueError("client_cert and client_key must be specified together")
        if type(max_events) is not int or max_events < 1:
            raise ValueError("max_events must be a positive integer")
        if type(max_attempts) is not int or not 1 <= max_attempts <= 10:
            raise ValueError("max_attempts must be between 1 and 10")
        if not all(type(value) in (int, float) and isfinite(value) for value in (timeout, retry_delay)):
            raise ValueError("timeout and retry_delay must be finite numbers")
        if not 0 < timeout <= 30 or not 0 <= retry_delay <= 5:
            raise ValueError("timeout must be in (0, 30] and retry_delay in [0, 5] seconds")

        self.path = Path(path).resolve()
        self.app, self.token = app, token
        self.ca_file, self.client_cert, self.client_key = ca_file, client_cert, client_key
        if self.secure:
            try:
                self._tls_context()
            except OSError as error:
                raise ValueError(f"certificate files could not be loaded: {error}") from None
        self.max_events, self.max_attempts = max_events, max_attempts
        self.timeout, self.retry_delay = timeout, retry_delay
        self.flush_lock = Lock()
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        # A remote queue stores its full address in the port column. This keeps local
        # queue files unchanged and makes any change of collector a mismatch.
        address = f"https://{self.host}:{self.port}" if self.secure else self.port
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("CREATE TABLE IF NOT EXISTS queue_owner (id INTEGER PRIMARY KEY, app TEXT, port INTEGER)")
            db.execute("INSERT OR IGNORE INTO queue_owner VALUES (1, ?, ?)", (app, address))
            if db.execute("SELECT app, port FROM queue_owner WHERE id = 1").fetchone() != (app, address):
                raise ValueError("queue belongs to a different app or collector address")
            db.execute("""CREATE TABLE IF NOT EXISTS queued_event (
                sequence INTEGER PRIMARY KEY,
                event_id TEXT NOT NULL UNIQUE,
                payload BLOB NOT NULL
            )""")

    @staticmethod
    def _endpoint(url):
        message = "collector URL must be http://127.0.0.1:<port> or https://<hostname>[:<port>]"
        try:
            endpoint = urlsplit(url if isinstance(url, str) else "")
            port = endpoint.port
        except ValueError:
            raise ValueError(message) from None
        if endpoint.path not in ("", "/") or endpoint.query or endpoint.fragment or port == 0:
            raise ValueError(message)
        if endpoint.scheme == "http" and port and endpoint.netloc == f"127.0.0.1:{port}":
            return False, "127.0.0.1", port
        host = endpoint.hostname or ""
        if (endpoint.scheme == "https" and HOSTNAME.fullmatch(host)
                and endpoint.netloc.lower() in (host, f"{host}:{port}")):
            return True, host, port or 443
        raise ValueError(message)

    def _tls_context(self):
        context = ssl.create_default_context(cafile=self.ca_file)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        if self.client_cert is not None:
            context.load_cert_chain(self.client_cert, self.client_key, password=_refuse_encrypted_key)
        return context

    def _connection(self):
        if self.secure:
            # Load the files on every flush so renewed certificates need no restart.
            return HTTPSConnection(self.host, self.port, timeout=self.timeout, context=self._tls_context())
        return HTTPConnection("127.0.0.1", self.port, timeout=self.timeout)

    def _connect(self):
        return sqlite3.connect(self.path)

    def tool_call(self, name, *, outcome, request_id=None):
        return self._enqueue("tool_call", name, outcome, request_id)

    def network_request(self, url, *, outcome, request_id=None):
        return self._enqueue("egress", _hostname(url), outcome, request_id)

    def guardrail(self, name, *, outcome, request_id=None):
        return self._enqueue("guardrail", name, outcome, request_id)

    def _enqueue(self, kind, target, outcome, request_id):
        if not isinstance(target, str) or not TARGET.fullmatch(target):
            raise ValueError("invalid tool name or hostname")
        if outcome not in ("allowed", "blocked"):
            raise ValueError("outcome must be allowed or blocked")
        event_id = uuid4().hex
        if request_id is None:
            request_id = event_id
        if not isinstance(request_id, str) or not IDENTIFIER.fullmatch(request_id):
            raise ValueError("invalid request ID")
        event = {
            "version": 1, "app": self.app, "kind": kind, "target": target, "outcome": outcome,
            "event_id": event_id, "request_id": request_id,
            "sent_at": datetime.now(timezone.utc).isoformat(),
        }
        payload = json.dumps(event).encode()
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT count(*) FROM queued_event").fetchone()[0] >= self.max_events:
                raise QueueFullError(f"audit queue is full ({self.max_events} events)")
            db.execute("INSERT INTO queued_event(event_id, payload) VALUES (?, ?)", (event_id, payload))
        return event_id

    def pending_count(self):
        with closing(self._connect()) as db:
            return db.execute("SELECT count(*) FROM queued_event").fetchone()[0]

    def flush(self, *, limit=100):
        """Send at most limit queued events, leaving unacknowledged events on disk."""
        if type(limit) is not int or limit < 1:
            raise ValueError("flush limit must be a positive integer")
        acknowledged = 0
        failure = None
        with self.flush_lock:
            if self.pending_count() == 0:
                return DeliveryResult(0, 0)
            try:
                connection = self._connection()
            except (OSError, ValueError):
                return DeliveryResult(0, self.pending_count(), "tls")
            with closing(connection):
                for _ in range(limit):
                    with closing(self._connect()) as db:
                        row = db.execute(
                            "SELECT event_id, payload FROM queued_event ORDER BY sequence LIMIT 1"
                        ).fetchone()
                    if row is None:
                        break
                    failure = self._deliver(connection, *row)
                    if failure:
                        break
                    with closing(self._connect()) as db, db:
                        acknowledged += db.execute(
                            "DELETE FROM queued_event WHERE event_id = ?", (row[0],)
                        ).rowcount
        return DeliveryResult(acknowledged, self.pending_count(), failure)

    def _deliver(self, connection, event_id, payload):
        """Return None once the collector has the event, or why it could not be sent."""
        for attempt in range(self.max_attempts):
            try:
                # http.client reconnects by itself if the last response closed the connection.
                connection.request("POST", "/api/collector/events", payload, {
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {self.token}",
                })
                with connection.getresponse() as response:
                    status = response.status
                    if status in (200, 201):
                        accepted = json.loads(response.read(8192))
                        if isinstance(accepted, dict) and accepted.get("event_id") == event_id:
                            if not response.isclosed():
                                connection.close()  # Unread data must not reach the next event.
                            return None
                    elif status not in (408, 429) and not 500 <= status < 600:
                        raise DeliveryRejectedError(status, event_id)
                failure = "server"
            except ssl.SSLError as error:
                # Python versions differ in how they report a link dropped mid-handshake.
                dropped = (isinstance(error, (ssl.SSLEOFError, ssl.SSLZeroReturnError))
                           or error.reason == "UNEXPECTED_EOF_WHILE_READING")
                if not dropped:
                    return "tls"  # Retrying straight away cannot fix a certificate.
                failure = "network"
            except (OSError, HTTPException):
                failure = "network"
            except ValueError:
                failure = "server"
            connection.close()
            if attempt + 1 < self.max_attempts:
                sleep(min(5, self.retry_delay * 2 ** attempt))
        return failure

def record_stream(stream, audit):
    """Accept metadata-only records from a language-neutral JSON Lines stream."""
    for number, line in enumerate(stream, 1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            if not isinstance(event, dict):
                raise ValueError("expected a JSON object")
            kind = event.get("kind")
            if kind == "heartbeat" and event.keys() == {"kind"}:
                audit.heartbeat()
            elif kind == "tool_call" and event.keys() == {"kind", "name", "outcome"}:
                audit.tool_call(event["name"], outcome=event["outcome"])
            elif kind == "egress" and event.keys() == {"kind", "url", "outcome"}:
                audit.network_request(event["url"], outcome=event["outcome"])
            else:
                raise ValueError("unexpected event kind or fields")
        except ValueError as exc:
            raise ValueError(f"input line {number}: {exc}") from None


def record_main(argv):
    """CLI entry point for one app's decision stream on standard input."""
    import argparse
    import sys

    parser = argparse.ArgumentParser(description=record_main.__doc__)
    parser.add_argument("--events", required=True, type=Path, help="Output JSONL snapshot")
    parser.add_argument("--app", required=True, help="Application name from the policy")
    parser.add_argument("--max-events", type=int, default=500)
    parser.add_argument("--retention-seconds", type=int, default=300)
    args = parser.parse_args(argv)
    try:
        audit = AuditAdapter(
            args.events, args.app, max_events=args.max_events,
            retention_seconds=args.retention_seconds,
        )
        record_stream(sys.stdin, audit)
    except (OSError, ValueError) as exc:
        print(f"audit recorder error: {exc}", file=sys.stderr)
        return 2
    return 0
