"""Record decision metadata for the AI Agent Network Watch dashboard."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.parse import urlsplit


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
        if not isinstance(url, str):
            raise ValueError("network destination must be an HTTP(S) URL")
        parsed = urlsplit(url)
        hostname = (parsed.hostname or "").rstrip(".")
        if parsed.scheme not in ("http", "https") or not hostname:
            raise ValueError("network destination must be an HTTP(S) URL with a hostname")
        self._decision("egress", hostname, outcome)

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
