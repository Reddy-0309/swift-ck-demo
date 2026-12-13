"""Open the main screens on a spread of devices and browser engines.

Safari (WebKit) stands in for iPhone, iPad and Mac Safari, Chromium for Android and Chrome/Edge, and
Firefox for desktop Firefox. Reports console errors, failed requests, sideways scrolling, tap targets
that are too small on touch screens, and form fields small enough to make iOS zoom the page.
Screenshots of each screen go to the output folder.
"""

import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:4173"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/devices")
OUT.mkdir(parents=True, exist_ok=True)
MIN_TAP = int(sys.argv[3]) if len(sys.argv) > 3 else 32

# (label, engine, playwright device name or None, viewport when None, touch)
PHONES = [
    ("iphone-se", "webkit", "iPhone SE", None, True),
    ("iphone-14-pro-max", "webkit", "iPhone 14 Pro Max", None, True),
    ("iphone-13-landscape", "webkit", "iPhone 13 landscape", None, True),
    ("pixel-7", "chromium", "Pixel 7", None, True),
    ("galaxy-s9", "chromium", "Galaxy S9+", None, True),
    ("small-phone-320", "chromium", None, (320, 568), True),
    ("firefox-phone-size", "firefox", None, (390, 844), False),
]
TABLETS = [
    ("ipad-gen7", "webkit", "iPad (gen 7)", None, True),
    ("ipad-gen7-landscape", "webkit", "iPad (gen 7) landscape", None, True),
    ("ipad-gen11", "webkit", "iPad (gen 11)", None, True),
    ("ipad-mini", "webkit", "iPad Mini", None, True),
    ("ipad-mini-landscape", "webkit", "iPad Mini landscape", None, True),
    ("ipad-pro-11", "webkit", "iPad Pro 11", None, True),
    ("ipad-pro-11-landscape", "webkit", "iPad Pro 11 landscape", None, True),
    ("ipad-pro-13-portrait", "webkit", None, (1024, 1366), True),
    ("ipad-split-view", "webkit", None, (438, 1024), True),
    ("galaxy-tab-s4", "chromium", "Galaxy Tab S4", None, True),
    ("galaxy-tab-s4-landscape", "chromium", "Galaxy Tab S4 landscape", None, True),
    ("galaxy-tab-s9", "chromium", "Galaxy Tab S9", None, True),
    ("galaxy-tab-s9-landscape", "chromium", "Galaxy Tab S9 landscape", None, True),
    ("nexus-10", "chromium", "Nexus 10", None, True),
    ("surface-pro-portrait", "chromium", None, (912, 1368), True),
    ("surface-pro-landscape", "chromium", None, (1368, 912), True),
]
LAPTOPS = [
    ("laptop-1024x768", "chromium", None, (1024, 768), False),
    ("laptop-1280x720", "chromium", None, (1280, 720), False),
    ("macbook-air-1280x800", "webkit", None, (1280, 800), False),
    ("laptop-1440x900", "chromium", None, (1440, 900), False),
    ("windows-125pct-1536x864", "chromium", None, (1536, 864), False),
    ("zoom-150pct-853x480", "chromium", None, (853, 480), False),
    ("zoom-200pct-640x360", "chromium", None, (640, 360), False),
    ("zoom-400pct-320x180", "chromium", None, (320, 180), False),
    ("firefox-1280x720", "firefox", None, (1280, 720), False),
    ("firefox-1024x768", "firefox", None, (1024, 768), False),
    ("safari-1024x768", "webkit", None, (1024, 768), False),
]
DESKTOPS = [
    ("desktop-1920", "chromium", None, (1920, 1080), False),
    ("monitor-2560", "chromium", None, (2560, 1440), False),
    ("safari-mac", "webkit", None, (1440, 900), False),
    ("firefox-desktop", "firefox", None, (1366, 768), False),
]
SETS = {"phones": PHONES, "tablets": TABLETS, "laptops": LAPTOPS, "desktops": DESKTOPS}
WHICH = sys.argv[4] if len(sys.argv) > 4 else "all"
MATRIX = [m for k, v in SETS.items() if WHICH in (k, "all") for m in v]
ADMIN = ("Sunita", ["/", "/learning", "/people", "/insights", "/settings", "/clients"])  # /clients is not allowed: must redirect home
STAFF = ("Platform Admin", ["/", "/clients", "/knowledge", "/sources", "/practice", "/programmes", "/catalogue", "/packages", "/integrations", "/activity", "/learning"])
LEARNER = ("Arjun", ["/field", "/field/course", "/field/practice"])
problems: list[str] = []


def scan(page, label: str, touch: bool) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(250)
    wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
    if wide > 1:
        problems.append(f"{label}: sideways scroll {wide}px")
    if touch:
        small = page.evaluate(
            """(min) => [...document.querySelectorAll('button, a[href], select, input:not([type=hidden]), [role=tab], summary')]
              .filter(e => { const r = e.getBoundingClientRect(); const cs = getComputedStyle(e);
                return r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && !e.closest('[hidden]')
                  && !(e.tagName === 'A' && e.closest('p, li, td, .small, .muted') && e.textContent.trim().split(' ').length > 3)
                  && Math.min(r.width, r.height) < min; })
              .map(e => (e.getAttribute('aria-label') || e.innerText || e.name || e.type || e.tagName).trim().slice(0, 24) + ' ' + Math.round(e.getBoundingClientRect().width) + 'x' + Math.round(e.getBoundingClientRect().height))""",
            MIN_TAP,
        )
        if small:
            problems.append(f"{label}: {len(small)} small tap target(s): {small[:5]}")
        zoom = page.evaluate(
            """[...document.querySelectorAll('input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=file]):not([type=color]), select, textarea')]
              .filter(e => e.getBoundingClientRect().width > 0 && parseFloat(getComputedStyle(e).fontSize) < 16)
              .map(e => (e.name || e.type || e.tagName) + ' ' + getComputedStyle(e).fontSize)"""
        )
        if zoom:
            problems.append(f"{label}: {len(zoom)} form field(s) under 16px (iOS zooms in): {zoom[:4]}")
    page.screenshot(path=str(OUT / (re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") + ".png")))


def main() -> None:
    with sync_playwright() as p:
        for name, engine, device, viewport, touch in MATRIX:
            browser = (
                getattr(p, engine).launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
                if engine == "chromium"
                else getattr(p, engine).launch()
            )
            for who, paths in (ADMIN, LEARNER, STAFF) if engine != "firefox" or WHICH != "phones" else (ADMIN, LEARNER):
                if device:
                    ctx = browser.new_context(**p.devices[device])
                else:
                    ctx = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]}, has_touch=touch)
                page = ctx.new_page()
                cur = {"l": name}
                page.on("console", lambda m, c=cur: m.type == "error" and problems.append(f"{c['l']}: console {m.text[:140]}"))
                page.on("pageerror", lambda e, c=cur: problems.append(f"{c['l']}: pageerror {str(e)[:140]}"))
                page.on("response", lambda r, c=cur: r.status >= 400 and problems.append(f"{c['l']}: http {r.status} {r.url[-60:]}"))
                try:
                    page.goto(BASE + "/signin")
                    page.get_by_role("button", name=re.compile(who)).first.click()
                    page.wait_for_selector("main h1, .field-body h1, .field-body h2", timeout=40000)
                except Exception as e:  # noqa: BLE001
                    problems.append(f"{name}/{who}: could not sign in: {str(e)[:100]}")
                    ctx.close()
                    continue
                for path in paths:
                    cur["l"] = f"{name}/{who}{path}"
                    try:
                        page.goto(BASE + path)
                        page.wait_for_selector("main h1, main h2, .field-body", timeout=30000)
                        scan(page, cur["l"], touch)
                    except Exception as e:  # noqa: BLE001
                        problems.append(f"{cur['l']}: {str(e)[:100]}")
                ctx.close()
            browser.close()
    seen: list[str] = []
    for pr in problems:
        if pr not in seen:
            seen.append(pr)
    for pr in seen:
        print(pr)
    print(f"\n{len(seen)} distinct problem(s)")
    sys.exit(1 if seen else 0)


main()
