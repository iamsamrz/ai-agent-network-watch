"""Read-only monitor for AI application audit events."""
import argparse
import html
import json
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path


def timestamp(value):
    if not isinstance(value, str):
        raise ValueError("timestamp must be a string")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("timestamp must include a time zone")
    return parsed


def read_policy(path):
    return validate_policy(json.loads(path.read_text(encoding="utf-8")))


def validate_policy(policy):
    if not isinstance(policy, dict) or not policy:
        raise ValueError("policy must map application names to rules")
    for app, rule in policy.items():
        if not app.strip() or not isinstance(rule, dict):
            raise ValueError("invalid application rule")
        ttl = rule.get("heartbeat_seconds")
        if type(ttl) is not int or ttl < 1:
            raise ValueError(f"{app}: heartbeat_seconds must be a positive integer")
        for field in ("tools", "egress_hosts"):
            values = rule.get(field)
            if not isinstance(values, list) or any(
                not isinstance(value, str) or not value.strip() for value in values
            ):
                raise ValueError(f"{app}: {field} must be a list of nonempty strings")
    return policy


def host(value):
    return value.rstrip(".").lower()


def decision_code(kind, target, outcome, rule):
    if kind == "tool_call" and target not in rule["tools"]:
        return "TOOL_OUTSIDE_POLICY"
    if kind == "egress" and host(target) not in {host(item) for item in rule["egress_hosts"]}:
        return "EGRESS_OUTSIDE_POLICY"
    if kind == "guardrail" and outcome == "blocked":
        return "GUARDRAIL_BLOCK"
    return None


def evaluate(path, policy, now):
    findings = set()
    heartbeats = {}
    with path.open(encoding="utf-8") as stream:
        for number, raw in enumerate(stream, 1):
            if not raw.strip():
                continue
            try:
                event = json.loads(raw)
                if not isinstance(event, dict):
                    raise ValueError("expected an object")
                app = event["app"]
                kind = event["kind"]
                at = timestamp(event["timestamp"])
                if not isinstance(app, str) or not app.strip() or at > now:
                    raise ValueError("invalid app or future timestamp")
                if kind not in ("heartbeat", "tool_call", "egress", "guardrail"):
                    raise ValueError("unknown event kind")
                if kind != "heartbeat":
                    target = event["target"]
                    outcome = event["outcome"]
                    if not isinstance(target, str) or not target.strip():
                        raise ValueError("target must be a nonempty string")
                    if outcome not in ("allowed", "blocked"):
                        raise ValueError("invalid outcome")
            except (KeyError, ValueError) as exc:
                raise ValueError(f"event line {number}: {exc}") from None

            if app not in policy:
                findings.add((app, "UNKNOWN_APP", "review"))
            elif kind == "heartbeat":
                heartbeats[app] = max(at, heartbeats.get(app, at))
            else:
                code = decision_code(kind, target, outcome, policy[app])
                if code:
                    findings.add((app, code, outcome))

    for app, rule in policy.items():
        last = heartbeats.get(app)
        if last is None or (now - last).total_seconds() > rule["heartbeat_seconds"]:
            findings.add((app, "HEARTBEAT_MISSING_OR_STALE", "review"))
    return findings


def emit(action, finding):
    app, code, outcome = finding
    print(json.dumps({"action": action, "app": app, "code": code, "outcome": outcome}),
          flush=True)


def render_report(findings, now):
    """Render a replay report shared by the CLI and dashboard."""
    def cell(value):
        escaped = html.escape(value)
        for char in "|[]*_`":
            escaped = escaped.replace(char, f"&#{ord(char)};")
        return " ".join(escaped.split())

    lines = [
        "# AI Agent Network Watch replay",
        "",
        f"Evaluated at {now.isoformat()}",
        "",
        f"Findings: {len(findings)}",
        "",
    ]
    if findings:
        lines.extend(["| Application | Finding | Recorded outcome |", "|---|---|---|"])
        lines.extend(
            "| " + " | ".join(map(cell, finding)) + " |"
            for finding in sorted(findings)
        )
    else:
        lines.append("No findings.")
    return "\n".join(lines) + "\n"


def write_report(path, findings, now):
    """Write a replay report without leaving partial output on failure."""
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as report:
        temporary = Path(report.name)
        try:
            report.write(render_report(findings, now))
            report.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    if sys.argv[1:2] == ["dashboard"]:
        from network_watch_dashboard import main as dashboard_main
        return dashboard_main(sys.argv[2:])

    if sys.argv[1:2] == ["record"]:
        from network_watch_adapter import record_main
        return record_main(sys.argv[2:])

    if sys.argv[1:2] == ["incident-timeline"]:
        from network_watch_dashboard.incident_timeline import main as timeline_main
        return timeline_main(sys.argv[2:])

    parser = argparse.ArgumentParser(
        description=__doc__, epilog="See dashboard, record, or incident-timeline --help for other commands.",
    )
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--events", required=True, type=Path)
    parser.add_argument("--report", type=Path, help="Write a Markdown replay report")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--at", type=timestamp, help="Evaluation time for fixture replay")
    mode.add_argument("--watch", type=int, metavar="SECONDS", help="Polling interval")
    args = parser.parse_args()
    if args.watch is not None and args.watch < 1:
        parser.error("--watch must be at least 1 second")

    if args.report and args.watch:
        parser.error("--report is only available for one-shot replay")
    if args.report and args.report.resolve() in {args.events.resolve(), args.policy.resolve()}:
        parser.error("--report must be separate from the policy and event files")

    previous = set()
    last_error = None
    try:
        policy = read_policy(args.policy)
        while True:
            try:
                now = args.at or datetime.now(timezone.utc)
                current = evaluate(args.events, policy, now)
                last_error = None
            except (OSError, ValueError) as exc:
                if not args.watch:
                    raise
                if str(exc) != last_error:
                    print(f"telemetry error: {exc}", file=sys.stderr, flush=True)
                    last_error = str(exc)
            else:
                if args.report:
                    write_report(args.report, current, now)
                for finding in sorted(current - previous):
                    emit("opened", finding)
                for finding in sorted(previous - current):
                    emit("cleared", finding)
                previous = current
                if not args.watch:
                    return 3 if current else 0
            time.sleep(args.watch)
    except KeyboardInterrupt:
        return 0
    except (OSError, ValueError) as exc:
        print(f"monitor error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
