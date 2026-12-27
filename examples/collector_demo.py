"""Send fictional decision metadata from two apps to the loopback collector."""
from datetime import datetime, timedelta, timezone
import json
import os
from urllib.request import Request, urlopen
from uuid import uuid4


def run(*, lag_seconds=0, sensitive_marker=None):
    tokens = json.loads(os.environ["WATCH_COLLECTOR_TOKENS"])
    samples = {
        "inventory-app": [("tool_call", "inventory.read", "allowed"),
                          ("egress", "unapproved.example.invalid", "blocked")],
        "change-review-app": [("egress", "review.example.invalid", "allowed"),
                              ("tool_call", "change.apply", "blocked")],
    }
    records = []
    for app, decisions in samples.items():
        request_id = uuid4().hex
        for kind, target, outcome in decisions:
            event = dict(version=1, app=app, event_id=uuid4().hex, request_id=request_id,
                         kind=kind, target=target, outcome=outcome,
                         sent_at=(datetime.now(timezone.utc) - timedelta(seconds=lag_seconds)).isoformat())
            if sensitive_marker is not None:
                event["context"] = {
                    "authorization": f"Bearer {sensitive_marker}",
                    "arguments": {"password": sensitive_marker, "headers": {"Cookie": sensitive_marker}},
                }
                if kind == "egress":
                    event["target"] = (
                        f"https://fictional:{sensitive_marker}@{target}/private/{sensitive_marker}"
                        f"?token={sensitive_marker}#{sensitive_marker}"
                    )
            request = Request("http://127.0.0.1:8765/api/collector/events", json.dumps(event).encode(),
                              {"Content-Type": "application/json", "Authorization": f"Bearer {tokens[app]}"})
            with urlopen(request, timeout=10) as response:
                records.append(json.load(response))
    return records


if __name__ == "__main__":
    for record in run():
        print(json.dumps(record))
