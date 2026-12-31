"""Inspect financial tabs inside the isolated browser."""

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
    for width in (1280, 390):
        page.set_viewport_size({"width": width, "height": 850})
        for view, labels in {
            "custos": ["Histórico de custos", "7,05", "Cobrança por média"],
            "faturamento": ["Carregar ciclo", "Usar valor Hidroluz", "Corrigir fatura"],
            "tarifas": ["Copiar tarifa vigente", "Cadastrar nova tarifa", "3,012345"],
        }.items():
            page.goto(f"http://127.0.0.1:8123/water-meter/{view}")
            for label in labels:
                page.get_by_text(label, exact=False).first.wait_for(state="visible", timeout=20000)
            assert page.locator("hui-error-card").count() == 0
            print(f"{view} at {width}px OK", flush=True)
    browser.close()
