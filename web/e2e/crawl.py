"""Crawl every reachable screen as several people at desktop and phone width.

Reports console errors, failed requests, text like "undefined" or "NaN", broken images, sideways
scrolling, and buttons without a name. Saves a screenshot of each screen for review.
"""

import re
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:4173"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "/tmp/crawl")
OUT.mkdir(parents=True, exist_ok=True)
SIZES = {"d": (1400, 900), "m": (390, 844)}
PEOPLE = {
    "admin": ("Platform Admin", ["/", "/clients", "/learning", "/catalogue", "/practice", "/practice/new", "/programmes", "/knowledge", "/sources", "/insights", "/packages", "/people", "/integrations", "/activity", "/settings"]),
    "logi": ("Sunita", ["/", "/learning", "/catalogue", "/practice", "/programmes", "/knowledge", "/insights", "/packages", "/people", "/settings"]),
    "bank": ("Neha Kulkarni", ["/", "/learning", "/people", "/insights", "/programmes"]),
    "worker": ("Arjun", ["/field", "/field/guide", "/field/course", "/field/practice"]),
    "forklift": ("Karthik", ["/field", "/field/guide", "/field/course", "/field/practice"]),
}
BAD_TEXT = re.compile(r"\bundefined\b|\bNaN\b|\[object|\bnull\b|Invalid Date|\{\{")
problems: list[str] = []


def check(page, label: str, size: str) -> None:
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(300)
    text = page.evaluate("document.body.innerText")
    for m in BAD_TEXT.finditer(text):
        s = text[max(0, m.start() - 30) : m.end() + 30].replace("\n", " ")
        problems.append(f"{label} [{size}] odd text: …{s}…")
    broken = page.evaluate("[...document.images].filter(i=>i.complete&&i.naturalWidth===0).map(i=>i.src.slice(0,80))")
    for b in broken:
        problems.append(f"{label} [{size}] broken image {b}")
    unnamed = page.evaluate(
        """[...document.querySelectorAll('button,a[href]')].filter(e=>!(e.innerText||'').trim()&&!e.getAttribute('aria-label')&&!e.getAttribute('title')&&!e.querySelector('img[alt]')).length"""
    )
    if unnamed:
        problems.append(f"{label} [{size}] {unnamed} button/link(s) without a name")
    if size == "m":
        wide = page.evaluate("document.documentElement.scrollWidth - innerWidth")
        if wide > 1:
            problems.append(f"{label} [{size}] sideways scroll {wide}px")
    if page.locator(".error, [role=alert]").count():
        t = page.locator(".error, [role=alert]").first.inner_text()[:100]
        problems.append(f"{label} [{size}] shows an error: {t}")
    slug = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
    page.screenshot(path=str(OUT / f"{size}-{slug}.png"), full_page=True)


def main() -> None:
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        for size, (w, h) in SIZES.items():
            for who, (persona, paths) in PEOPLE.items():
                ctx = browser.new_context(viewport={"width": w, "height": h})
                page = ctx.new_page()
                cur = {"l": ""}
                page.on("console", lambda m, c=cur: m.type == "error" and problems.append(f"{c['l']} console: {m.text[:160]}"))
                page.on("pageerror", lambda e, c=cur: problems.append(f"{c['l']} pageerror: {str(e)[:160]}"))
                page.on("response", lambda r, c=cur: r.status >= 400 and problems.append(f"{c['l']} http {r.status} {r.url[-70:]}"))
                page.goto(BASE + "/signin")
                page.evaluate("sessionStorage.clear()")
                page.goto(BASE + "/signin")
                page.get_by_role("button", name=re.compile(persona)).first.click()
                page.wait_for_selector(".field-body h1, .field-body h2, .page-head h1, main h1", timeout=30000)
                for path in paths:
                    label = f"{who}{path}"
                    cur["l"] = f"[{label} {size}]"
                    page.goto(BASE + path)
                    page.wait_for_selector("main h1, main h2, .field-body", timeout=20000)
                    check(page, label, size)
                    # open each tab on the page
                    tabs = page.get_by_role("tab")
                    names = [tabs.nth(i).inner_text().strip() for i in range(tabs.count())]
                    for i, name in enumerate(names):
                        try:
                            page.get_by_role("tab").nth(i).click()
                            check(page, f"{label} tab {name.splitlines()[0]}", size)
                        except Exception as e:  # noqa: BLE001
                            problems.append(f"{label} tab {name}: {str(e)[:80]}")
                # follow detail links one level deep (first few per pattern) to reach editors, previews, steps
                seen_pat: dict[str, int] = {}
                for path in paths:
                    page.goto(BASE + path)
                    try:
                        page.wait_for_selector("main h1, main h2, .field-body", timeout=15000)
                    except Exception:  # noqa: BLE001
                        continue
                    page.wait_for_load_state("networkidle")
                    hrefs = page.evaluate(
                        "[...new Set([...document.querySelectorAll('main a[href^=\"/\"], .field-body a[href^=\"/\"]')].map(a=>a.getAttribute('href')))]"
                    )
                    for href in hrefs:
                        if href.startswith("/api") or href in paths or href in ("/", "/field"):
                            continue
                        pat = re.sub(r"[0-9a-f]{8}-[0-9a-f-]{20,}|[0-9a-f]{16,}", "ID", href)
                        pat = re.sub(r"\?.*", "", pat)
                        if seen_pat.get(pat, 0) >= 1:
                            continue
                        seen_pat[pat] = seen_pat.get(pat, 0) + 1
                        label = f"{who}{href[:60]}"
                        cur["l"] = f"[{label} {size}]"
                        page.goto(BASE + href)
                        try:
                            page.wait_for_selector("main h1, main h2, .field-body, .lx-player", timeout=15000)
                        except Exception:  # noqa: BLE001
                            problems.append(f"{label} [{size}] did not render")
                            continue
                        check(page, label, size)
                        tabs = page.get_by_role("tab")
                        for i in range(tabs.count()):
                            nm = tabs.nth(i).inner_text().strip().splitlines()[0]
                            try:
                                tabs.nth(i).click()
                                check(page, f"{label} tab {nm}", size)
                            except Exception as e:  # noqa: BLE001
                                problems.append(f"{label} tab {nm}: {str(e)[:80]}")
                ctx.close()
        browser.close()
    seen = set()
    for pr in problems:
        if pr not in seen:
            seen.add(pr)
            print(pr)
    print(f"\n{len(seen)} distinct problem(s)")
    sys.exit(1 if seen else 0)


main()
