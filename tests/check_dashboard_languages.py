"""Verify all four browser options and save their actual Markdown downloads."""
import argparse
from contextlib import contextmanager
from html import unescape
from pathlib import Path
import subprocess

from playwright.sync_api import expect, sync_playwright


@contextmanager
def dashboard(command, url):
    if url:
        yield url
        return
    with subprocess.Popen([command, "dashboard", "--port", "0"],
                          stdout=subprocess.PIPE, text=True) as server:
        try:
            yield server.stdout.readline().strip().split()[-1]
        finally:
            server.terminate()
            server.wait(timeout=5)


def check(page, url, reports):
    page.goto(url, timeout=10000)
    for key, label in (
        ("shell", "Linux shell"), ("java", "Java"), ("cpp", "C++"), ("flex", "Lex/Flex"),
    ):
        page.get_by_label("Language example").select_option(key)
        page.get_by_role("button", name="Run language example").click()
        expect(page.get_by_role("status").first).to_have_text(
            f"{label} replay complete. 2 active findings.", timeout=25000
        )
        rows = page.locator("#findings li")
        expect(rows).to_have_count(2)
        expect(rows.filter(has_text="Tool outside policy")).to_contain_text("Outcome: blocked")
        expect(rows.filter(has_text="Destination outside policy")).to_contain_text("Outcome: blocked")
        link = page.get_by_role("link", name="Download Markdown report")
        expect(link).to_have_attribute("href", f"/api/language/{key}.md")
        with page.expect_download(timeout=10000) as received:
            link.click()
        downloaded = received.value
        assert downloaded.suggested_filename == f"{key}-example.md"
        path = reports / downloaded.suggested_filename
        downloaded.save_as(path)
        lines = unescape(path.read_text(encoding="utf-8")).splitlines()
        assert "Findings: 2" in lines
        assert {line for line in lines if line.startswith("| audit-demo |")} == {
            "| audit-demo | EGRESS_OUTSIDE_POLICY | blocked |",
            "| audit-demo | TOOL_OUTSIDE_POLICY | blocked |",
        }
        report = page.request.get(f"{url}/api/language/{key}.md")
        assert report.ok and path.read_bytes() == report.body()
        print(f"{label}: two expected findings and matching Markdown download")
    assert page.request.get(f"{url}/api/live").json() == {"enabled": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--command", help="Installed CLI to launch")
    mode.add_argument("--url", help="URL of a running dashboard")
    parser.add_argument("--reports", type=Path, default=Path("verified-reports"))
    args = parser.parse_args()
    args.reports.mkdir(parents=True, exist_ok=True)
    with dashboard(args.command, args.url) as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            check(browser.new_page(accept_downloads=True), url, args.reports)
        finally:
            browser.close()


if __name__ == "__main__":
    main()
