"""Send fictional decision metadata from two apps to the loopback collector."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import os
import time
from urllib.request import Request, urlopen
from uuid import uuid4



HEALTHY_TOOLS = {"inventory-app": "inventory.read", "change-review-app": "change.review"}


def send(event, token):
    request = Request("http://127.0.0.1:8765/api/collector/events", json.dumps(event).encode(),
                      {"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def emit_healthy(app, token):
    return send({
        "version": 1, "app": app, "event_id": uuid4().hex, "request_id": uuid4().hex,
        "kind": "tool_call", "target": HEALTHY_TOOLS[app], "outcome": "allowed",
        "sent_at": datetime.now(timezone.utc).isoformat(),
    }, token)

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
            records.append(send(event, tokens[app]))
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--heartbeat-app", choices=HEALTHY_TOOLS,
                        help="Continuously send fictional allowed audit events from one app")
    args = parser.parse_args()
    if args.heartbeat_app is None:
        for record in run():
            print(json.dumps(record))
        return
    token = json.loads(os.environ["WATCH_COLLECTOR_TOKENS"])[args.heartbeat_app]
    try:
        while True:
            print(json.dumps(emit_healthy(args.heartbeat_app, token)), flush=True)
            time.sleep(3)
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()
