"""Build a read-only WhyFlagged timeline from GitHub and a local collector."""
import argparse
from datetime import timedelta, timezone
import json
from pathlib import Path
import re
from urllib.request import urlopen

from ai_agent_network_watch import timestamp


def read_json(url):
    with urlopen(url, timeout=10) as response:
        payload = response.read(1_048_577)
    if len(payload) > 1_048_576:
        raise ValueError("Source response exceeds 1 MiB")
    return json.loads(payload)


def fetch_advisory(ghsa):
    if not re.fullmatch(r"GHSA-(?:[23456789cfghjmpqrvwx]{4}-){2}[23456789cfghjmpqrvwx]{4}", ghsa):
        raise ValueError("Invalid GitHub advisory ID")
    return read_json(f"https://api.github.com/advisories/{ghsa}")


def runtime_entry(alert):
    observed_at = timestamp(alert["sent_at"] or alert["received_at"])
    return {
        "kind": "runtime_alert",
        "observed_at": observed_at.isoformat(),
        "collector_incident_id": alert["id"],
        "finding": alert["finding"],
        "target": alert["target"],
        "outcome": alert["outcome"],
    }


def refresh_timeline(review, collector):
    reviewed_at = timestamp(review["reviewed_at"]).astimezone(timezone.utc)
    alerts = collector.incident_findings(
        review["service"], reviewed_at, reviewed_at + timedelta(hours=24),
    )
    advisory = fetch_advisory(review["advisory_id"])
    if not alerts:
        return None
    report = build_timeline(review, advisory, {"incident": alerts[0]}, alerts[0]["id"])
    report["timeline"].extend(runtime_entry(alert) for alert in alerts[1:])
    return report


def build_timeline(review, advisory, collector, incident_id):
    ghsa = review["advisory_id"]
    if advisory["ghsa_id"] != ghsa or advisory.get("withdrawn_at"):
        raise ValueError("GitHub did not return the requested active advisory")

    ecosystem, package = review["ecosystem"], review["package"]
    ranges = [
        item["vulnerable_version_range"]
        for item in advisory["vulnerabilities"]
        if item["package"] == {"ecosystem": ecosystem, "name": package}
    ]
    if not ranges:
        raise ValueError("The advisory does not list the review's ecosystem and package")

    alert = collector["incident"]
    if alert["id"] != incident_id or not alert["finding"]:
        raise ValueError("Collector did not return the requested alert")
    reviewed_at = timestamp(review["reviewed_at"])
    observed_at = timestamp(alert["sent_at"] or alert["received_at"])
    if not review["service"] or review["service"] != alert["app"]:
        raise ValueError("Review and alert must refer to the same service")
    if not timedelta(0) <= observed_at - reviewed_at <= timedelta(hours=24):
        raise ValueError("Alert must follow the PR review within 24 hours")

    return {
        "schema_version": 1,
        "status": "needs_review",
        "relationship": "unconfirmed",
        "service": alert["app"],
        "timeline": [
            {
                "kind": "dependency_advisory",
                "observed_at": reviewed_at.isoformat(),
                "pull_request": review["pull_request"],
                "advisory_id": ghsa,
                "advisory_url": f"https://github.com/advisories/{ghsa}",
                "ecosystem": ecosystem,
                "package": package,
                "affected_ranges": ranges,
            },
            runtime_entry(alert),
        ],
        "next_checks": [
            "Confirm which dependency version is deployed and compare it with the advisory.",
            "Review the request logs to determine what initiated the request and whether data was sent.",
        ],
    }


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--review", type=Path, required=True, help="PR dependency-review metadata JSON")
    parser.add_argument("--collector-port", type=int, required=True)
    parser.add_argument("--incident-id", type=int, required=True)
    args = parser.parse_args(argv)
    if not 1 <= args.collector_port <= 65535 or not 1 <= args.incident_id < 10**18:
        parser.error("Expected a valid collector port and incident ID")
    try:
        review = json.loads(args.review.read_text(encoding="utf-8"))
        advisory = fetch_advisory(review["advisory_id"])
        collector = read_json(
            f"http://127.0.0.1:{args.collector_port}/api/collector/incidents/{args.incident_id}.json"
        )
        report = build_timeline(review, advisory, collector, args.incident_id)
    except (KeyError, TypeError, ValueError, OSError, OverflowError) as error:
        parser.error(f"Could not build incident timeline: {error}")
    print(json.dumps(report, indent=2))
    return 0
