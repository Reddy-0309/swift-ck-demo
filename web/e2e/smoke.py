"""Smoke walk of every Console and Field page against a running API, failing on any error."""

import re
import sys
import time
from playwright.sync_api import expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:4173"
SHOTS = sys.argv[2] if len(sys.argv) > 2 else "/tmp/shots"


def main() -> None:
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 1400, "height": 950}, accept_downloads=True)
        page = ctx.new_page()
        page.on("console", lambda m: m.type == "error" and problems.append(f"console: {m.text}"))
        page.on("pageerror", lambda e: problems.append(f"pageerror: {e}"))
        page.on("response", lambda r: r.status >= 400 and problems.append(f"http {r.status}: {r.url}"))

        def sign_in(name: str) -> None:
            page.goto(BASE + "/signin")
            page.evaluate("sessionStorage.clear()")
            page.goto(BASE + "/signin")
            page.get_by_role("button", name=re.compile(name)).first.click()
            expect(page.locator(".field-body h1, .page-head h1").first).to_be_visible(timeout=30000)

        sign_in("Platform Admin")
        page.screenshot(path=f"{SHOTS}/console-home.png")
        for path in ["/clients", "/learning", "/catalogue", "/practice", "/programmes", "/knowledge", "/sources", "/insights", "/packages", "/people", "/integrations", "/activity"]:
            page.goto(BASE + path)
            expect(page.locator(".page-head h1")).to_be_visible(timeout=20000)
            page.wait_for_load_state("networkidle")
            page.screenshot(path=f"{SHOTS}/console{path.replace('/', '-')}.png")
        # People: add a worker through the form, then deactivate them again.
        username = f"smoke.{int(time.time())}"
        page.goto(BASE + "/people")
        page.get_by_role("button", name="Add a person").click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_label("Name", exact=True).fill("Smoke Tester")
        dialog.get_by_label("Username", exact=False).fill(username)
        dialog.get_by_label("Job").select_option(index=1)
        dialog.get_by_label("Temporary password").fill("smoke-pass-1")
        dialog.get_by_role("button", name="Add person").click()
        row = page.locator(".table tbody tr", has_text=username)
        expect(row).to_be_visible(timeout=15000)
        row.get_by_role("button", name="Deactivate").click()
        expect(row.get_by_text("Deactivated")).to_be_visible(timeout=15000)

        page.goto(BASE + "/knowledge")
        page.locator(".table tbody a").first.click()
        expect(page.locator(".page-head h1")).to_be_visible()
        for tab in ["Content", "Languages", "Media", "History"]:
            page.get_by_role("tab", name=re.compile(tab)).click()
            page.wait_for_load_state("networkidle")
            page.screenshot(path=f"{SHOTS}/detail-{tab.lower()}.png")

        # Practice: author a scenario end to end.
        code = f"smoke-scenario-{int(time.time())}"
        page.goto(BASE + "/practice")
        page.get_by_role("link", name="New scenario").click()
        page.get_by_label("Title").fill("Smoke scenario")
        page.get_by_label("Code").fill(code)
        page.get_by_label("Task it practises").select_option(index=1)
        page.get_by_label("Guide it practises").select_option(index=1)
        page.get_by_label("Situation").fill("A spill is spreading near the entrance.")
        page.get_by_label("Rule R1").fill("Warn others first")
        page.get_by_label("Rule R2").fill("Clean it up safely")
        page.get_by_label("Question").nth(0).fill("You see a spill. What do you do?")
        page.get_by_label("Question").nth(1).fill("A different spill is near the till. What now?")
        page.get_by_role("button", name="Add a hint").click()
        for variant in (0, 1):
            for i, (label, good) in enumerate([("Walk past", False), ("Block it off and clean it", True), ("Ignore it", False)]):
                n = variant * 3 + i
                page.get_by_label("What the worker chooses").nth(n).fill(f"{label} {variant}")
                page.get_by_label("What happens next").nth(n).fill("Something happens.")
                page.get_by_label("Feedback", exact=True).nth(n).fill("Because of the rules.")
                if good:
                    boxes = page.locator("fieldset").nth(n).get_by_role("checkbox")
                    boxes.nth(0).check()
                    boxes.nth(1).check()
        page.get_by_role("button", name="Save scenario").click()
        expect(page.locator(".table tbody tr", has_text="Smoke scenario").first).to_be_visible(timeout=15000)
        page.screenshot(path=f"{SHOTS}/console-practice.png")

        # Clients: onboard a new client, land in its catalogue and add a task.
        stamp = int(time.time())
        page.goto(BASE + "/clients")
        page.get_by_role("button", name="Add a client").click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_label("Organisation name").fill(f"Smoke Foods {stamp}")
        dialog.get_by_label("Short name").fill("Smoke")
        dialog.get_by_label("Code").fill(f"smoke-{stamp}")
        dialog.get_by_role("button", name="Add client").click()
        expect(page.locator(".page-head h1")).to_have_text("Catalogue", timeout=15000)
        page.get_by_role("button", name="Add").first.click()
        dialog = page.get_by_role("dialog")
        dialog.get_by_label("Name people see").fill("Washing the line")
        dialog.get_by_label("Code", exact=False).fill("T-WASH")
        dialog.get_by_role("button", name="Add", exact=True).click()
        expect(page.get_by_text("Washing the line")).to_be_visible(timeout=15000)
        page.screenshot(path=f"{SHOTS}/console-catalogue-new.png")

        sign_in("Arjun")
        page.screenshot(path=f"{SHOTS}/field-home.png")
        page.get_by_role("link", name=re.compile("Parcel pickup")).first.click()
        expect(page.locator(".answer-card, .no-answer").first).to_be_visible(timeout=20000)
        page.screenshot(path=f"{SHOTS}/field-guide.png")

    print("\n".join(problems) if problems else "no problems")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
