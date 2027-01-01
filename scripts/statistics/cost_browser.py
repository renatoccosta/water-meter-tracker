"""Verify the rendered Energy dashboard inside the isolated browser."""

import json
import sys

from playwright.sync_api import sync_playwright

with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page(
        viewport={"width": 1280, "height": 940}, locale="en-US", timezone_id="America/Sao_Paulo"
    )
    auth = {
        "access_token": sys.stdin.read(),
        "expires": 4102444800000,
        "expires_in": 1800,
        "hassUrl": "http://127.0.0.1:8123",
        "clientId": "http://localhost/",
    }
    page.add_init_script(f"localStorage.hassTokens = JSON.stringify({json.dumps(auth)})")
    page.clock.install(time="2027-01-01T18:00:00Z")
    page.goto("http://127.0.0.1:8123/energy/water")
    for volume, amount in [(2, "6.50"), (1, "3.25")]:
        label = f"Water total {volume} m³ R${amount}"
        page.get_by_role("row", name=label).wait_for(timeout=15000)
        page.get_by_role("application", name="Chart").wait_for()
        page.locator("canvas").first.wait_for()
        page.wait_for_timeout(2200)
        print(label)
        if volume == 2:
            page.get_by_role("button", name="Previous", exact=True).press("Enter")
    browser.close()
