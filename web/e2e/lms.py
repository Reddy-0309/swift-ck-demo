"""Walk the learning features: build a course, host a SCORM package, take it as a learner."""

import re
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "api"))
from app.services.lms import samples  # noqa: E402

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:4173"
SHOTS = sys.argv[2] if len(sys.argv) > 2 else "/tmp/shots"


def main() -> None:
    Path(SHOTS).mkdir(parents=True, exist_ok=True)
    zip_path = Path(tempfile.mkdtemp()) / "refresher-2004.zip"
    zip_path.write_bytes(samples.scorm2004("E2E uploaded SCORM 2004 module"))
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 1400, "height": 950})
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

        # ---- manager: browse, build, publish
        sign_in("Manoj")
        page.goto(BASE + "/learning")
        expect(page.locator(".page-head h1")).to_have_text("Learning")
        expect(page.locator(".lx-course").first).to_be_visible(timeout=20000)
        page.screenshot(path=f"{SHOTS}/lms-list.png")
        page.get_by_role("tab", name=re.compile("Results")).click()
        expect(page.locator(".stats .stat").first).to_be_visible(timeout=20000)
        page.screenshot(path=f"{SHOTS}/lms-results.png")

        title = f"E2E course {int(time.time())}"
        page.get_by_role("tab", name=re.compile("Courses")).click()
        page.get_by_role("button", name="New course").first.click()
        dlg = page.get_by_role("dialog")
        dlg.get_by_label("Course title").fill(title)
        dlg.get_by_role("button", name="Create course").click()
        expect(page.locator(".page-head h1")).to_contain_text(title, timeout=15000)

        page.get_by_role("button", name="Lesson").first.click()
        dlg = page.get_by_role("dialog")
        dlg.get_by_label("Title").fill("Read this first")
        dlg.get_by_label("Heading").fill("Approved guidance")
        dlg.get_by_label("Paragraph").fill("Always use the current guide.")
        dlg.get_by_role("button", name="Add to course").click()
        expect(page.locator(".lx-editlist li")).to_have_count(1, timeout=15000)

        page.get_by_role("button", name="Quiz").first.click()
        dlg = page.get_by_role("dialog")
        dlg.get_by_label("Title").fill("Check")
        dlg.get_by_role("button", name="Add a question").click()
        dlg.get_by_label("Question 1", exact=True).fill("Which guide do you follow?")
        dlg.get_by_label("Answer 1", exact=True).fill("The approved one")
        dlg.get_by_label("Answer 2", exact=True).fill("Any one")
        dlg.get_by_label("Answer 1 is right").check()
        dlg.get_by_role("button", name="Add to course").click()
        expect(page.locator(".lx-editlist li")).to_have_count(2, timeout=15000)

        page.get_by_role("button", name="Upload package").click()
        dlg = page.get_by_role("dialog")
        dlg.locator("input[type=file]").set_input_files(str(zip_path))
        dlg.get_by_role("button", name="Upload", exact=True).click()
        expect(page.locator(".lx-editlist li")).to_have_count(3, timeout=20000)
        expect(page.locator(".lx-editlist")).to_contain_text("SCORM 2004")
        page.screenshot(path=f"{SHOTS}/lms-builder.png")

        page.get_by_role("tab", name=re.compile("Assign")).click()
        page.get_by_role("button", name="Add rule").click()
        page.get_by_role("tab", name=re.compile("Content")).click()
        page.get_by_role("button", name="Publish").click()
        expect(page.get_by_role("button", name="Take offline")).to_be_visible(timeout=15000)
        page.get_by_role("tab", name=re.compile("Assign")).click()
        page.get_by_role("button", name="Add rule").click()  # a second rule applies at once now it is live
        page.wait_for_timeout(500)
        page.screenshot(path=f"{SHOTS}/lms-assign.png")

        # preview as the manager
        page.get_by_role("link", name="Preview as learner").click()
        expect(page.locator(".lx-head h1")).to_contain_text(title, timeout=15000)

        # ---- learner: take the course
        sign_in("Arjun")
        page.goto(BASE + "/field/course")
        card = page.locator(".lx-card", has_text=title)
        expect(card).to_be_visible(timeout=20000)
        page.screenshot(path=f"{SHOTS}/lms-field-list.png")
        card.locator("a").first.click()
        expect(page.locator(".lx-head h1")).to_contain_text(title)
        page.screenshot(path=f"{SHOTS}/lms-field-outline.png")
        page.get_by_role("link", name=re.compile("Start")).click()
        page.get_by_role("button", name="Mark as done").click()
        page.get_by_role("button", name=re.compile("Next: Check")).click()
        page.get_by_label("The approved one").check()
        page.get_by_role("button", name="Check my answers").click()
        expect(page.get_by_text("Passed", exact=False).first).to_be_visible(timeout=15000)
        page.screenshot(path=f"{SHOTS}/lms-field-quiz.png")
        page.get_by_role("button", name=re.compile("Next:")).click()

        page.get_by_role("button", name="Start module").click()
        frame = page.frame_locator("iframe")
        expect(frame.get_by_text("Why approved guidance matters")).to_be_visible(timeout=20000)
        page.screenshot(path=f"{SHOTS}/lms-field-package.png")
        frame.get_by_role("button", name="Next").click()
        frame.get_by_role("button", name="Next").click()
        frame.get_by_label("Stop and ask your supervisor for the current guide").check()
        frame.get_by_role("button", name="Finish").click()
        expect(frame.get_by_text("Well done")).to_be_visible(timeout=15000)
        expect(page.get_by_role("link", name="View your certificate")).to_be_visible(timeout=20000)
        page.get_by_role("link", name="View your certificate").click()
        expect(page.locator(".lx-cert")).to_contain_text(title)
        page.screenshot(path=f"{SHOTS}/lms-certificate.png")
        verify = page.locator(".lx-cert p.small").inner_text().split("/verify/")[-1].strip()

        # ---- public verification, no sign-in
        page.evaluate("sessionStorage.clear()")
        page.goto(f"{BASE}/verify/{verify}")
        expect(page.get_by_text("This certificate is genuine")).to_be_visible(timeout=15000)
        browser.close()

    real = [p for p in problems if "401" not in p or "/api/auth/me" not in p]
    if real:
        print("PROBLEMS:\n" + "\n".join(real))
        sys.exit(1)
    print("ok")


if __name__ == "__main__":
    main()
