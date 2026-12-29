from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from examples.slack_pilot_receiver import Relay


TOKEN = "s" * 32
PAYLOAD = {
    "id": "recurrence-reminder:" + "a" * 64,
    "type": "unacknowledged_recurrence",
    "tool": "inventory.export",
    "app": "inventory-staging",
    "reviewer": "staging-reviewer",
    "prior_decision": "Lookup access only.",
    "incident_url": "http://127.0.0.1:8765/incidents/3#collector",
}
RECEIVER = """
from http.server import HTTPServer
from pathlib import Path
import json
import sys
from examples.slack_pilot_receiver import Handler, Relay

def send(payload):
    with Path(sys.argv[2]).open('a') as out:
        out.write(json.dumps(payload) + '\\n')
    return True

with HTTPServer(('127.0.0.1', 0), Handler) as server:
    server.authorization = b'Bearer ' + b's' * 32
    server.relay = Relay(sys.argv[1], send)
    print(server.server_port, flush=True)
    server.serve_forever()
"""


@contextmanager
def receiver(database, deliveries):
    with subprocess.Popen([sys.executable, "-c", RECEIVER, str(database), str(deliveries)],
                          stdout=subprocess.PIPE, text=True) as process:
        try:
            yield int(process.stdout.readline())
        finally:
            process.terminate()
            process.wait(timeout=10)


def post(port, payload=PAYLOAD, token=TOKEN):
    with closing(HTTPConnection("127.0.0.1", port, timeout=3)) as client:
        client.request("POST", "/incidents", json.dumps(payload), {
            "Authorization": f"Bearer {token}",
            "Idempotency-Key": payload["id"],
            "Content-Type": "application/json",
        })
        with client.getresponse() as response:
            return response.status


class SlackPilotReceiverTests(unittest.TestCase):
    def test_confirmed_reminder_does_not_repost_after_receiver_process_restart(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / "relay.db"
            deliveries = Path(directory) / "messages.jsonl"
            with receiver(database, deliveries) as port:
                self.assertEqual(post(port, token="invalid"), 401)
                self.assertFalse(deliveries.exists())
                self.assertEqual(post(port), 204)
            with receiver(database, deliveries) as port:
                self.assertEqual(post(port), 204)
                self.assertEqual(post(port, dict(PAYLOAD, reviewer="other")), 409)
            self.assertEqual([json.loads(line) for line in deliveries.read_text().splitlines()], [PAYLOAD])

    def test_unconfirmed_delivery_is_not_reposted_after_restart(self):
        with TemporaryDirectory() as directory:
            database = Path(directory) / "relay.db"
            attempts = []
            def send(payload):
                attempts.append(payload)
                raise TimeoutError
            self.assertEqual(Relay(database, send).deliver(PAYLOAD), 503)
            self.assertEqual(Relay(database, send).deliver(PAYLOAD), 503)
            self.assertEqual(attempts, [PAYLOAD])
