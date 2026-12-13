"""Accessibility scan (axe-core, WCAG 2.2 AA rules) of the main screens at desktop and phone widths.

This finds what a machine can find. It does not replace trying the app with a screen reader and on real devices.
"""

import json
import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:4173"
SHOTS = sys.argv[2] if len(sys.argv) > 2 else "/tmp/shots"
AXE = (Path(__file__).resolve().parents[1] / "node_modules/axe-core/axe.min.js").read_text()
TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"]
SIZES = {"desktop": (1400, 900), "phone": (390, 844), "narrow": (320, 640)}

found: dict[str, dict] = {}
overflow: list[str] = []


def scan(page, label: str, size: str) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(400)
    page.evaluate(AXE) if not page.evaluate("typeof axe !== 'undefined'") else None
    result = page.evaluate("axe.run(document, {runOnly: {type: 'tag', values: %s}})" % json.dumps(TAGS))
    for v in result["violations"]:
        key = f"{v['id']}"
        entry = found.setdefault(key, {"impact": v["impact"], "help": v["help"], "where": {}})
        nodes = [re.sub(r"\s+", " ", n["html"])[:110] for n in v["nodes"][:3]]
        entry["where"][f"{label} [{size}]"] = nodes
    if size != "desktop":
        wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        if wide > 1:
            overflow.append(f"{label} [{size}] scrolls sideways by {wide}px")


def sign_in(page, name: str) -> None:
    page.goto(BASE + "/signin")
    page.evaluate("sessionStorage.clear()")
    page.goto(BASE + "/signin")
    page.get_by_role("button", name=re.compile(name)).first.click()
    page.wait_for_selector(".field-body h1, .field-body h2, .page-head h1", timeout=30000)


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        for size, (w, h) in SIZES.items():
            ctx = browser.new_context(viewport={"width": w, "height": h})
            page = ctx.new_page()
            page.goto(BASE + "/signin")
            scan(page, "Sign in", size)

            sign_in(page, "Sunita")
            for label, path, tab in [
                ("Home", "/", None),
                ("Courses", "/learning", None),
                ("Paths", "/learning", "Paths"),
                ("Groups", "/learning", "Groups"),
                ("Results", "/learning", "Results"),
                ("Reminders", "/learning", "Reminders"),
                ("People", "/people", None),
                ("Branding", "/settings", None),
                ("Single sign-on", "/settings", "Single sign-on"),
            ]:
                page.goto(BASE + path)
                if tab:
                    page.get_by_role("tab", name=tab).click()
                scan(page, label, size)
            # who is stuck / certificates views
            page.goto(BASE + "/learning")
            page.get_by_role("tab", name="Results").click()
            for v in ("Who is stuck", "Certificates"):
                page.get_by_role("button", name=v).click() if page.get_by_role("button", name=v).count() else page.get_by_text(v, exact=True).click()
                scan(page, f"Results: {v}", size)
            # a course: builder tabs
            page.goto(BASE + "/learning")
            page.locator(".lx-course").first.click()
            page.wait_for_selector(".page-head h1")
            for tab in ("Content", "Assign", "Results", "Settings"):
                page.get_by_role("tab", name=re.compile(tab)).click()
                scan(page, f"Course: {tab}", size)
            page.get_by_role("tab", name="Content").click()
            page.get_by_role("button", name="Upload video").click()
            scan(page, "Upload video dialog", size)
            page.keyboard.press("Escape")

            sign_in(page, "Arjun")
            page.goto(BASE + "/field/course")
            scan(page, "My courses", size)
            page.locator(".lx-card a").first.click()
            page.wait_for_selector(".lx-head h1")
            scan(page, "Course outline", size)
            page.get_by_role("link", name=re.compile("Start|Continue")).first.click()
            page.wait_for_selector(".lx-player")
            scan(page, "Step", size)
            page.goto(BASE + "/field")
            scan(page, "Field home", size)
            ctx.close()
        browser.close()

    serious = {k: v for k, v in found.items() if v["impact"] in ("serious", "critical")}
    print(f"{len(found)} rule(s) flagged; {len(serious)} serious or critical; {len(overflow)} layout overflow(s)")
    for k, v in found.items():
        print(f"\n[{v['impact']}] {k}: {v['help']}")
        for where, nodes in list(v["where"].items())[:6]:
            print(f"   - {where}")
            for n in nodes[:1]:
                print(f"       {n}")
    for o in overflow:
        print("OVERFLOW:", o)
    Path(SHOTS).mkdir(parents=True, exist_ok=True)
    Path(SHOTS, "a11y.json").write_text(json.dumps({"found": found, "overflow": overflow}, indent=1))
    sys.exit(1 if serious or overflow else 0)


if __name__ == "__main__":
    main()
