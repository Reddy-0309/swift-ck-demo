"""Browser check of both host demos. Needs the Swift API and these hosts running."""

import sys

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:9000"
problems = []
with sync_playwright() as p:
    b = p.chromium.launch(
        executable_path="/usr/bin/google-chrome", args=["--no-sandbox"]
    )
    pg = b.new_page()
    pg.on(
        "console", lambda m: m.type == "error" and problems.append(f"console: {m.text}")
    )
    pg.on("pageerror", lambda e: problems.append(f"page: {e}"))
    pg.goto(f"{BASE}/portal")
    pg.select_option("#user", "citizen")
    pg.click('button.sec:has-text("Proof of address")')
    pg.wait_for_selector("#answer ol")
    assert "Approved procedure" in pg.inner_text("#answer")
    pg.click('button.sec:has-text("Income-proof review")')
    pg.wait_for_selector("#answer .deny")
    pg.select_option("#user", "officer")
    pg.wait_for_selector("#answer ol")
    pg.screenshot(path="/tmp/shots/host-portal.png")
    pg.goto(f"{BASE}/bank")
    pg.click('button.sec:has-text("Suspicious transaction")')
    pg.wait_for_selector("#answer ol")
    pg.screenshot(path="/tmp/shots/host-bank.png")
    b.close()
print("\n".join(problems) or "no problems")
