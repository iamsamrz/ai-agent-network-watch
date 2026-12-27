"""Queue the fictional sample decisions for one app, then attempt delivery."""
import argparse
import json
import os
from pathlib import Path
from uuid import uuid4

from collector_demo import SAMPLE_DECISIONS
from network_watch_adapter import HTTPAuditAdapter


def record_sample(adapter):
    request_id = uuid4().hex
    event_ids = []
    for kind, target, outcome in SAMPLE_DECISIONS[adapter.app]:
        if kind == "tool_call":
            event_id = adapter.tool_call(target, outcome=outcome, request_id=request_id)
        else:
            event_id = adapter.network_request(f"https://{target}", outcome=outcome, request_id=request_id)
        event_ids.append(event_id)
    return event_ids


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", choices=SAMPLE_DECISIONS, required=True)
    parser.add_argument("--queue", type=Path, required=True)
    parser.add_argument("--flush-only", action="store_true", help="Deliver existing events without recording more")
    args = parser.parse_args()
    tokens = json.loads(os.environ["WATCH_COLLECTOR_TOKENS"])
    adapter = HTTPAuditAdapter(args.queue, args.app, tokens[args.app])
    event_ids = [] if args.flush_only else record_sample(adapter)
    result = adapter.flush()
    print(json.dumps({"app": args.app, "recorded_event_ids": event_ids,
                      "acknowledged": result.acknowledged, "pending": result.pending}))


if __name__ == "__main__":
    main()
