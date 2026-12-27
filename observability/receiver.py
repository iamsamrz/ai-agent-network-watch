"""Local Alertmanager webhook receiver with bounded notification history."""
from collections import OrderedDict, deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from threading import Lock


class Notifications:
    def __init__(self):
        self.lock = Lock()
        self.history = deque(maxlen=200)
        self.episodes = OrderedDict()

    def receive(self, payload):
        pending = []
        for alert in payload["alerts"]:
            labels = alert["labels"]
            status = alert["status"]
            if status not in ("firing", "resolved"):
                raise ValueError("invalid alert status")
            key = alert["fingerprint"], alert["startsAt"]
            if not all(isinstance(part, str) and part for part in key):
                raise ValueError("invalid alert episode")
            pending.append((key, {
                "status": status,
                "alert": labels["alertname"],
                "app": labels.get("app"),
                "starts_at": key[1],
                "fingerprint": key[0],
                "dashboard": alert.get("annotations", {}).get("dashboard"),
            }))
        with self.lock:
            for key, row in pending:
                previous = self.episodes.get(key)
                if previous == row["status"] or previous == "resolved":
                    continue
                self.history.append(row)
                self.episodes[key] = row["status"]
                self.episodes.move_to_end(key)
                if len(self.episodes) > self.history.maxlen:
                    self.episodes.popitem(last=False)

    def snapshot(self):
        with self.lock:
            return list(self.history)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/notifications" or self.headers.get("Host") != "127.0.0.1:8766":
            self.send_error(404)
            return
        data = json.dumps(self.server.notifications.snapshot()).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        if (self.path != "/webhook" or self.headers.get("Host") != "alert-receiver:8080"
                or self.headers.get("Origin") is not None):
            self.send_error(404)
            return
        self.connection.settimeout(5)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 262144 or self.headers.get("Transfer-Encoding"):
                raise ValueError("invalid body length")
            payload = json.loads(self.rfile.read(size))
            if not isinstance(payload.get("alerts"), list):
                raise ValueError("invalid alert list")
            self.server.notifications.receive(payload)
        except (AttributeError, KeyError, TypeError, ValueError, TimeoutError):
            self.send_error(400, "Invalid Alertmanager notification")
            return
        self.send_response(204)
        self.end_headers()


if __name__ == "__main__":
    with ThreadingHTTPServer(("0.0.0.0", 8080), Handler) as server:
        server.notifications = Notifications()
        server.serve_forever()
