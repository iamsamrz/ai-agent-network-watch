"""Exercise a staging receiver over authenticated HTTP."""
from contextlib import closing
from hmac import compare_digest
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from secrets import token_urlsafe
from threading import Thread

from examples.staging_handoff import HandoffOutbox


class StagingReceiver(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/incidents":
            self.send_error(404)
            return
        expected = f"Bearer {self.server.token}".encode()
        if not compare_digest(self.headers.get("Authorization", "").encode(), expected):
            self.send_error(401)
            return
        if not self.server.available:
            self.send_error(503)
            return
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        key = self.headers["Idempotency-Key"]
        assert key == payload["id"]
        self.server.notifications.setdefault(key, payload)
        self.send_response(503 if self.server.lose_ack else 204)
        self.end_headers()


def verify_handoff(database, report, report_url):
    with HTTPServer(("127.0.0.1", 0), StagingReceiver) as server:
        server.token = token_urlsafe(32)
        server.available = True
        server.lose_ack = False
        server.notifications = {}
        worker = Thread(target=server.serve_forever)
        worker.start()
        try:
            with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=2)) as client:
                client.request("POST", "/incidents")
                with client.getresponse() as response:
                    assert response.status == 401
            assert not server.notifications
            outbox = HandoffOutbox(database, server.server_port, server.token)
            assert outbox.enqueue(report, report_url)
            assert outbox.flush() == 0
            assert len(server.notifications) == 1
            (notification,) = server.notifications.values()
            assert notification["tool"] == "inventory.export"
            assert notification["reason"] == report["reason"]
            assert notification["next_step"] == report["next_step"]
            assert notification["report_url"] == report_url
            assert not outbox.enqueue(report, report_url)
            assert outbox.flush() == 0 and len(server.notifications) == 1
            # Re-run the same scenario against an empty receiver and outbox.
            # Simulate an outage, then a delivery whose acknowledgement is lost.
            server.notifications.clear()
            server.available = False
            outage_db = database.with_name("outage.db")
            outbox = HandoffOutbox(outage_db, server.server_port, server.token)
            assert outbox.enqueue(report, report_url)
            assert outbox.flush() == 1 and not server.notifications
            server.available = True
            server.lose_ack = True
            outbox = HandoffOutbox(outage_db, server.server_port, server.token)
            assert outbox.flush() == 1 and len(server.notifications) == 1
            server.lose_ack = False
            assert outbox.flush() == 0 and len(server.notifications) == 1
            assert next(iter(server.notifications.values())) == notification
        finally:
            server.shutdown()
            worker.join()
    return {
        "delivered": 1,
        "duplicate_replay_delivered": 0,
        "outage_pending": 1,
        "recovery_delivered": 1,
    }
