"""Inspect Energy configuration inside the isolated browser."""

import json
import sys

from playwright.sync_api import sync_playwright

with sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    page = browser.new_page(locale="en-US")
    auth = {
        "access_token": sys.stdin.read(),
        "expires": 4102444800000,
        "expires_in": 1800,
        "hassUrl": "http://127.0.0.1:8123",
        "clientId": "http://localhost/",
    }
    page.add_init_script(f"localStorage.hassTokens = JSON.stringify({json.dumps(auth)})")
    page.goto("http://127.0.0.1:8123/config/energy/water")
    page.get_by_role("link", name="Lab Water").click(timeout=10000)
    for field, label in (
        ("Water consumption", "Lab Water"),
        ("Entity with the total costs (BRL)", "Lab Cost"),
    ):
        page.get_by_role("button", name=f"{field} {label}").click()
        option = page.get_by_role("option", name=f"{label} water_meter_tracker", selected=True)
        option.wait_for(state="visible", timeout=10000)
        option.click()
        print(f"Energy selector OK: {field} -> {label}")
    browser.close()
