"""Verify live collection, Chromium downloads, and persistence across container replacement."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from examples.collector_demo import run

URL = "http://127.0.0.1:8765"


@contextmanager
def stack():
    project = "watch-collector-" + secrets.token_hex(4)

    def compose(*args):
        subprocess.run(["docker", "compose", "-p", project, *args], cwd=ROOT, check=True)

    try:
        compose("up", "-d", "--build")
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

def main():
    os.environ["WATCH_COLLECTOR_TOKENS"] = json.dumps({
        app: secrets.token_urlsafe(32) for app in ("inventory-app", "change-review-app")
    })
    with stack() as compose, sync_playwright() as playwright, TemporaryDirectory() as directory:
        wait_for_collector()
        records = run()
        assert [row["finding"] for row in records] == [
            None, "EGRESS_OUTSIDE_POLICY", None, "TOOL_OUTSIDE_POLICY",
        ]
        alerts = [row for row in records if row["finding"]]
        browser = playwright.chromium.launch()
        page = browser.new_page()
        before = inspect(page, alerts, Path(directory))
        check_policy_lab(page)
        compose("restart", "watch")
        wait_for_collector()
        assert inspect(browser.new_page(), alerts, Path(directory)) == before
        compose("up", "-d", "--force-recreate", "--no-build")
        wait_for_collector()
        assert inspect(browser.new_page(), alerts, Path(directory)) == before
        browser.close()
        print("Both apps: two allowed events, two blocked alerts, and four identical downloads after restart and recreation.")


if __name__ == "__main__":
    main()
