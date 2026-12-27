"""Installed-wheel browser smoke test for the four bundled language examples."""
import subprocess
import sys

from playwright.sync_api import expect, sync_playwright


with subprocess.Popen(
    [sys.argv[1], "dashboard", "--port", "0"],
    stdout=subprocess.PIPE, text=True,
) as server:
    try:
        url = server.stdout.readline().strip().split()[-1]
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page()
            page.goto(url, timeout=10000)
            for key, label in (
                ("shell", "Linux shell"), ("java", "Java"),
                ("cpp", "C++"), ("flex", "Lex/Flex"),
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
                response = page.request.get(f"{url}/api/language/{key}.md")
                assert response.ok and "Findings: 2" in response.text()
                print(f"{label}: two expected findings in the dashboard")
            assert page.request.get(f"{url}/api/live").json() == {"enabled": False}
            browser.close()
    finally:
        server.terminate()
        server.wait(timeout=5)
