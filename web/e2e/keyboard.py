"""Keyboard checks on tablet/laptop widths: Tab shows a focus ring, Esc closes the drawer and dialogs."""
import re, sys
from playwright.sync_api import sync_playwright

base = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:4173"
bad = []
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
    for w, h in ((820, 1180), (1024, 768), (1366, 768)):
        pg = b.new_page(viewport={"width": w, "height": h})
        pg.goto(base)
        pg.get_by_role("button", name=re.compile("Sunita")).click()
        pg.wait_for_selector("main#main")
        pg.keyboard.press("Tab")
        ring = pg.evaluate("""() => { const e = document.activeElement; if (!e || e === document.body) return 'none';
          const s = getComputedStyle(e); return (s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0) || s.boxShadow !== 'none' ? 'ok' : 'missing'; }""")
        if ring != "ok":
            bad.append(f"{w}: no visible focus ring after Tab ({ring})")
        menu = pg.locator(".mobile-bar button").first
        if menu.is_visible():
            menu.focus(); pg.keyboard.press("Enter")
            pg.wait_for_timeout(300)
            pg.keyboard.press("Escape"); pg.wait_for_timeout(300)
            open_ = pg.evaluate("() => document.querySelector('.sidebar')?.getBoundingClientRect().right > 0")
            if open_:
                bad.append(f"{w}: Esc did not close the navigation drawer")
        pg.goto(base + "/people"); pg.wait_for_selector("main#main")
        pg.get_by_role("button", name="Add a person").click(); pg.wait_for_timeout(300)
        pg.keyboard.press("Escape"); pg.wait_for_timeout(300)
        if pg.locator("dialog[open]").count():
            bad.append(f"{w}: Esc did not close the dialog")
        pg.close()
    b.close()
print("\n".join(bad) or "keyboard: ok")
sys.exit(1 if bad else 0)
