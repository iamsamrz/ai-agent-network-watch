from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from examples.slack_pilot_receiver import Relay, slack_sender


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
from pathlib import Path
import json
import sys
from examples.slack_pilot_receiver import make_server

def send(payload):
    with Path(sys.argv[2]).open('a') as out:
        out.write(json.dumps(payload) + '\\n')
    return True

with make_server(0, 's' * 32, sys.argv[1], send) as server:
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


class FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def read(self, size):
        return self.body[:size]


class FakeSlack:
    """Stands in for HTTPSConnection and plays back one outcome per connection."""

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.requests = []

    def __call__(self, host, timeout):
        assert (host, timeout) == ("hooks.slack.com", 2)
        self.outcome = self.outcomes.pop(0)
        return self

    def connect(self):
        if self.outcome[0] == "connect":
            raise self.outcome[1]

    def request(self, method, path, body, headers):
        self.requests.append((method, path, json.loads(body)))

    def getresponse(self):
        if self.outcome[0] == "response":
            raise self.outcome[1]
        return FakeResponse(*self.outcome)

    def close(self):
        pass


WEBHOOK = "https://hooks.slack.com/services/T0/B0/example"
OK = (200, b"ok")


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

    def deliver(self, *outcomes, payload=PAYLOAD):
        """Deliver once per outcome through the real Slack sender, restarting the relay each time."""
        slack = FakeSlack(*outcomes)
        with TemporaryDirectory() as directory, patch("examples.slack_pilot_receiver.HTTPSConnection", slack):
            statuses = [Relay(Path(directory) / "relay.db", slack_sender(WEBHOOK)).deliver(payload)
                        for _ in outcomes]
        return statuses, slack.requests

    def test_reminder_is_resent_when_slack_definitely_did_not_post_it(self):
        failures = {
            "dns": ("connect", socket.gaierror("dns")),
            "refused": ("connect", ConnectionRefusedError()),
            "connect timeout": ("connect", socket.timeout()),
            "rate limited": (429, b"rate_limited"),
            "rejected": (404, b"no_service"),
            "server error": (500, b"rollup_error"),
        }
        for name, failure in failures.items():
            with self.subTest(name):
                statuses, requests = self.deliver(failure, OK, OK)
                self.assertEqual(statuses, [503, 204, 204])
                # The confirmed delivery is last: the third call sends nothing.
                self.assertEqual(len(requests), 1 if failure[0] == "connect" else 2)

    def test_reminder_is_not_resent_when_the_outcome_is_unknown(self):
        for name, outcome in {
            "lost response": ("response", socket.timeout()),
            "reset": ("response", ConnectionResetError()),
            "bad gateway": (502, b""),
            "gateway timeout": (504, b""),
            "unexpected body": (200, b"proxy page"),
        }.items():
            with self.subTest(name):
                statuses, requests = self.deliver(outcome, OK)
                self.assertEqual(statuses, [503, 503])
                self.assertEqual(len(requests), 1)

    def test_message_escapes_slack_markup_and_keeps_fields_on_one_line(self):
        _, requests = self.deliver(OK, payload=dict(
            PAYLOAD, tool="<!channel> <https://evil.example|open>", prior_decision="A & B\nReminder ID: fake"))
        method, path, message = requests[0]
        self.assertEqual((method, path), ("POST", "/services/T0/B0/example"))
        self.assertEqual(message["text"].splitlines(), [
            "WhyFlagged staging reminder: &lt;!channel&gt; &lt;https://evil.example|open&gt;",
            "App: inventory-staging",
            "Reviewer: staging-reviewer",
            "Previous decision: A &amp; B Reminder ID: fake",
            "Open private incident on the collector host: " + PAYLOAD["incident_url"],
            "Reminder ID: " + PAYLOAD["id"],
        ])
        self.assertIs(message["mrkdwn"], False)

    def test_only_slack_incoming_webhook_urls_are_accepted(self):
        for url in ("", WEBHOOK.replace("https", "http"), WEBHOOK.replace("slack.com", "slack.com.evil.example"),
                    WEBHOOK + "?x=1", WEBHOOK + "#x", "https://hooks.slack.com/workflows/T0/B0/example"):
            with self.subTest(url), self.assertRaises(ValueError):
                slack_sender(url)

    def test_idle_connection_does_not_block_a_reminder(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with receiver(root / "relay.db", root / "messages.jsonl") as port:
                with socket.create_connection(("127.0.0.1", port)):
                    self.assertEqual(post(port), 204)

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_database_is_private_to_its_owner(self):
        with TemporaryDirectory() as directory:
            for name in ("new.db", "existing.db"):
                database = Path(directory) / name
                if name == "existing.db":
                    database.touch()
                    database.chmod(0o644)
                Relay(database, lambda payload: True)
                self.assertEqual(stat.S_IMODE(database.stat().st_mode), 0o600)
