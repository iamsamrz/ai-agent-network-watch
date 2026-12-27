"""Verify live collection, Chromium downloads, and persistence across container replacement."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from examples.collector_demo import run

URL = "http://127.0.0.1:8765"
GRAFANA = "http://127.0.0.1:3000"


@contextmanager
def stack():
    project = "watch-collector-" + secrets.token_hex(4)

    def compose(*args):
        subprocess.run(["docker", "compose", "-p", project, "--profile", "observability", *args], cwd=ROOT, check=True)

    try:
        image_mode = "--no-build" if os.environ.get("WATCH_VERIFY_PUBLISHED_IMAGE") == "1" else "--build"
        compose("up", "-d", image_mode)
        yield compose
    finally:
        compose("down", "--volumes")


def wait_for_collector():
    for _ in range(60):
        try:
            with urlopen(f"{URL}/api/collector/timeline", timeout=2) as response:
                if json.load(response)["enabled"]:
                    return
        except (OSError, URLError):
            pass
        time.sleep(0.5)
    raise RuntimeError("Collector did not start")


def inspect(page, alerts, output):
    page.goto(URL)
    expect(page.get_by_role("heading", name="Collector timeline")).to_be_visible()
    rows = page.locator("#collector-events li")
    expect(rows).to_have_count(4)
    expect(page.locator("#collector-count")).to_have_text("2 alerts in view")
    for target in ("inventory.read", "review.example.invalid"):
        expect(rows.filter(has_text=target)).to_contain_text("Within policy")
    for label in ("Destination outside policy", "Tool outside policy"):
        expect(rows.filter(has_text=label)).to_contain_text("App outcome: blocked")

    reports = {}
    for alert in alerts:
        for extension, label in (("json", "JSON"), ("md", "Markdown")):
            name = f"collector-incident-{alert['id']}.{extension}"
            with page.expect_download() as download:
                page.get_by_role("link", name=f"Download incident #{alert['id']} as {label}").click()
            assert download.value.suggested_filename == name
            path = output / name
            download.value.save_as(path)
            reports[name] = path.read_bytes()
            if extension == "json":
                report = json.loads(reports[name])
                assert report["incident"] == alert
                assert [row["app"] for row in report["timeline"]] == [alert["app"]] * 2
                assert [row["outcome"] for row in report["timeline"]] == ["allowed", "blocked"]
            else:
                assert alert["finding"].encode() in reports[name]
                assert b"allowed" in reports[name] and b"blocked" in reports[name]
    return reports



def check_policy_lab(page):
    lab = page.get_by_role("region", name="Policy Lab")
    expect(lab).to_be_visible()
    lab.get_by_role("button", name="Load sample proposal").click()
    lab.get_by_role("button", name="Compare policies").click()
    expect(lab.get_by_role("status")).to_have_text("4 events evaluated · 1 new · 1 cleared · 1 unchanged")
    expected = {
        "new": ("inventory.read", "Current: No alert → Proposed: Tool outside policy"),
        "cleared": ("unapproved.example.invalid", "Current: Destination outside policy → Proposed: No alert"),
        "unchanged": ("change.apply", "Current: Tool outside policy → Proposed: Tool outside policy"),
    }
    for category, (target, findings) in expected.items():
        row = lab.locator(f"#policy-lab-{category} li")
        expect(row).to_have_count(1)
        expect(row).to_contain_text(target)
        expect(row).to_contain_text(findings)
    expect(page.locator("#collector-count")).to_have_text("2 alerts in view")
    lab.get_by_label("Proposed policy JSON").fill("{")
    lab.get_by_role("button", name="Compare policies").click()
    expect(lab.get_by_role("status")).to_contain_text("Comparison failed:")
    expect(lab.locator("#policy-lab-results")).to_be_hidden()
    lab.get_by_role("button", name="Copy active policy into editor").click()
    lab.get_by_role("button", name="Compare policies").click()
    expect(lab.get_by_role("status")).to_have_text("4 events evaluated · 0 new · 0 cleared · 2 unchanged")
    print("Policy Lab: one new, one cleared, and one unchanged alert for the sample proposal.")


def query(expression, label=None):
    proxy = f"{GRAFANA}/api/datasources/proxy/uid/agent-watch-prometheus/api/v1/query"
    with urlopen(f"{proxy}?{urlencode({'query': expression})}", timeout=5) as response:
        data = json.load(response)
    assert data["status"] == "success", data
    return {row["metric"].get(label): float(row["value"][1]) for row in data["data"]["result"]}


def wait_for(description, check):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            if check():
                return
        except OSError:
            pass
        time.sleep(0.5)
    raise AssertionError(f"Timed out waiting for {description}")


def check_grafana(browser, dashboard):
    def drop(body, expected):
        request = Request(URL + "/api/collector/events", body, {"Content-Type": "application/json"})
        try:
            urlopen(request, timeout=5).close()
        except HTTPError as error:
            assert error.code == expected
            error.close()
        else:
            raise AssertionError(f"Expected HTTP {expected}")

    drop(b"{", 400)
    drop(b'{"app":"inventory-app"}', 401)
    panels = {panel["title"]: panel["targets"][0]["expr"] for panel in dashboard["panels"]}
    assert set(panels) == {"Event lag", "Dropped events", "Stale apps", "Alert rate"}
    apps = {"inventory-app", "change-review-app"}

    def reports_lag():
        values = query(panels["Event lag"], "app")
        return values.keys() == apps and all(3 <= value < 5 for value in values.values())

    wait_for("three-second lag for both apps", reports_lag)
    wait_for("drop counters", lambda: query(panels["Dropped events"], "reason") == {
        "malformed": 1, "unauthorized": 1, "invalid": 0, "unavailable": 0,
    })
    wait_for("both apps fresh", lambda: query(panels["Stale apps"], "app") == dict.fromkeys(apps, 0))
    wait_for("positive alert rates", lambda: (
        (values := query(panels["Alert rate"], "app")).keys() == apps and all(rate > 0 for rate in values.values())
    ))
    wait_for("only inventory app stale", lambda: query(panels["Stale apps"], "app") == {
        "inventory-app": 1, "change-review-app": 0,
    })
    page = browser.new_page()
    page.goto(f"{GRAFANA}/d/agent-watch-collector")
    for title in panels:
        expect(page.get_by_role("heading", name=title, exact=True)).to_be_visible(timeout=20000)
    print("Grafana: verified event lag, drop counters, fresh-to-stale transition, and positive alert rates for both sample apps.")


def check_retention(compose, browser, records, secret, directory):
    alerts = [row for row in records if row["finding"]]
    first_export = inspect(browser.new_page(), alerts, directory)
    assert all(secret.encode() not in body for body in first_export.values())
    assert all("context" not in row for row in records)
    assert any(row["target"] == "unapproved.example.invalid" for row in records)
    with urlopen(f"{URL}/api/collector/timeline", timeout=10) as response:
        assert secret.encode() not in response.read()

    database_check = """
from pathlib import Path
import sqlite3
import sys
files = list(Path('/data').glob('watch.sqlite3*'))
assert files and all(sys.argv[1].encode() not in path.read_bytes() for path in files)
with sqlite3.connect('/data/watch.sqlite3') as db:
    assert db.execute('SELECT count(*) FROM collected_event').fetchone()[0] == int(sys.argv[2])
"""
    compose("exec", "-T", "watch", "python", "-c", database_check, secret, "4")
    recent = run(sensitive_marker=secret)
    recent_alerts = [row for row in recent if row["finding"]]

    # Age only the first batch so cleanup is deterministic without sleeping for retention.
    age_first_batch = """
import sqlite3
import sys
with sqlite3.connect('/data/watch.sqlite3') as db:
    db.execute('UPDATE collected_event SET received_at = ? WHERE id <= ?',
               ('2000-01-01T00:00:00+00:00', int(sys.argv[1])))
"""
    compose("exec", "-T", "watch", "python", "-c", age_first_batch, str(max(row["id"] for row in records)))
    os.environ["WATCH_COLLECTOR_RETENTION_SECONDS"] = "120"
    compose("up", "-d", "--force-recreate", "--no-build", "watch")
    wait_for_collector()
    compose("exec", "-T", "watch", "python", "-c", database_check, secret, "4")
    for old_alert in alerts:
        for suffix in ("json", "md"):
            try:
                urlopen(f"{URL}/api/collector/incidents/{old_alert['id']}.{suffix}", timeout=10).close()
            except HTTPError as error:
                assert error.code == 404
                error.close()
            else:
                raise AssertionError("Expired incident export still exists")
    downloads = inspect(browser.new_page(), recent_alerts, directory)
    assert all(secret.encode() not in body for body in downloads.values())
    print("Data protection: both apps' fictional secrets were absent from SQLite, timeline, and all downloads. "
          "Configured retention removed four aged events and left four recent events and their exports available.")


def check_policy_history(compose, browser, directory):
    os.environ["WATCH_COLLECTOR_RETENTION_SECONDS"] = "3600"
    compose("up", "-d", "--force-recreate", "--no-build", "watch")
    wait_for_collector()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    start, end = now - timedelta(minutes=11), now - timedelta(minutes=9)
    seed = """
import sqlite3
import sys

historical_at, boundary, recent_at = sys.argv[1:]
rows = [
    ('inventory-app', 'history-new', 'tool_call', 'inventory.read', 'allowed', historical_at),
    ('inventory-app', 'history-cleared', 'egress', 'unapproved.example.invalid', 'blocked', historical_at),
    ('inventory-app', 'history-unchanged', 'guardrail', 'guard.demo', 'blocked', historical_at),
    ('change-review-app', 'history-other-app', 'tool_call', 'change.apply', 'blocked', historical_at),
    ('inventory-app', 'history-end-boundary', 'guardrail', 'guard.demo', 'blocked', boundary),
]
rows.extend(('inventory-app', f'history-noise-{i}', 'tool_call', 'inventory.read',
             'allowed', recent_at) for i in range(101))
with sqlite3.connect('/data/watch.sqlite3') as db:
    db.executemany(
        "INSERT INTO collected_event(app,event_id,kind,target,outcome,received_at,request_id) "
        "VALUES (?,?,?,?,?,?,'historical-policy-demo')", rows
    )
    db.execute("UPDATE collector_sequence SET last_id = (SELECT max(id) FROM collected_event)")
"""
    compose("exec", "-T", "watch", "python", "-c", seed,
            (now - timedelta(minutes=10)).isoformat(), end.isoformat(), now.isoformat())
    with urlopen(f"{URL}/api/collector/timeline", timeout=10) as response:
        latest = json.load(response)["events"]
    assert len(latest) == 100 and all(event["event_id"].startswith("history-noise-") for event in latest)

    page = browser.new_page()
    page.goto(URL)
    lab = page.get_by_role("region", name="Policy Lab")
    lab.get_by_role("button", name="Load sample proposal").click()
    proposed = json.loads(lab.get_by_label("Proposed policy JSON").input_value())
    lab.get_by_label("App", exact=True).select_option("inventory-app")
    lab.get_by_label("From (UTC)", exact=True).fill(start.replace(tzinfo=None).isoformat())
    lab.get_by_label("To (UTC, exclusive)", exact=True).fill(end.replace(tzinfo=None).isoformat())
    lab.get_by_role("button", name="Compare policies").click()
    expect(lab.get_by_role("status")).to_have_text("3 events evaluated · 1 new · 1 cleared · 1 unchanged")
    with page.expect_download() as download:
        lab.get_by_role("button", name="Download review JSON").click()
    assert download.value.suggested_filename == "policy-review.json"
    saved = directory / download.value.suggested_filename
    download.value.save_as(saved)
    review = json.loads(saved.read_text())
    assert review["proposed_policy"] == proposed
    assert review["current_policy"]["inventory-app"]["tools"] == ["inventory.read"]
    assert review["evaluated"] == 3
    assert review["filters"] == {"app": "inventory-app", "start": start.isoformat(),
                                 "end": end.isoformat(), "time_field": "received_at"}
    for category in ("new", "cleared", "unchanged"):
        assert [row["event_id"] for row in review[category]] == [f"history-{category}"]
    lab.get_by_label("App", exact=True).select_option("change-review-app")
    expect(lab.get_by_role("button", name="Download review JSON")).to_be_hidden()
    lab.get_by_role("button", name="Compare policies").click()
    expect(lab.get_by_role("status")).to_have_text("1 event evaluated · 0 new · 0 cleared · 1 unchanged")
    print("Policy Lab history: Chromium saved the proposed policy and all three finding groups "
          "for an app and UTC range outside the latest 100 events.")

def main():
    os.environ["WATCH_COLLECTOR_TOKENS"] = json.dumps({
        app: secrets.token_urlsafe(32) for app in ("inventory-app", "change-review-app")
    })
    with TemporaryDirectory() as directory:
        verify_stack(Path(directory))


def verify_stack(directory):
    policy = json.loads((ROOT / "examples/collector-policy.json").read_text())
    policy["inventory-app"]["heartbeat_seconds"] = 25
    path = directory / "policy.json"
    path.write_text(json.dumps(policy))
    os.environ["WATCH_POLICY"] = str(path)
    with stack() as compose, sync_playwright() as playwright:
        wait_for_collector()
        with_policy = "watch_collector_app_stale"
        wait_for("Prometheus baseline through Grafana", lambda: query(with_policy, "app") == {
            "inventory-app": 1, "change-review-app": 1,
        })
        with urlopen(f"{GRAFANA}/api/dashboards/uid/agent-watch-collector", timeout=10) as response:
            dashboard = json.load(response)["dashboard"]
        secret = "fictional-private-" + secrets.token_hex(12)
        records = run(lag_seconds=3, sensitive_marker=secret)
        assert [row["finding"] for row in records] == [
            None, "EGRESS_OUTSIDE_POLICY", None, "TOOL_OUTSIDE_POLICY",
        ]
        alerts = [row for row in records if row["finding"]]
        browser = playwright.chromium.launch()
        page = browser.new_page()
        check_grafana(browser, dashboard)
        before = inspect(page, alerts, Path(directory))
        check_policy_lab(page)
        compose("restart", "watch")
        wait_for_collector()
        assert inspect(browser.new_page(), alerts, Path(directory)) == before
        compose("up", "-d", "--force-recreate", "--no-build")
        wait_for_collector()
        assert inspect(browser.new_page(), alerts, Path(directory)) == before
        check_retention(compose, browser, records, secret, Path(directory))
        report_directory = os.environ.get("WATCH_REPORT_DIRECTORY")
        if report_directory:
            output = Path(report_directory)
            output.mkdir(parents=True, exist_ok=True)
            for name, report in before.items():
                assert secret.encode() not in report
                (output / name).write_bytes(report)
        collector_page = ROOT / "network_watch_dashboard/index.html"
        if "policy-lab-app" in collector_page.read_text():
            check_policy_history(compose, browser, Path(directory))
        browser.close()
        print("Both apps: two allowed events, two blocked alerts, and four identical downloads after restart and recreation.")


if __name__ == "__main__":
    main()
