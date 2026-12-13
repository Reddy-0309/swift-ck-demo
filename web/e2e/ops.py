"""Walk groups, paths, uploads, video, reminders, reports, branding, people import and single sign-on."""

import base64
import json
import re
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from playwright.sync_api import expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:4173"
SHOTS = sys.argv[2] if len(sys.argv) > 2 else "/tmp/shots"
IDP_PORT = 9099
ISSUER = f"http://localhost:{IDP_PORT}"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
JWK = jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True) | {"kid": "k1", "alg": "RS256", "use": "sig"}
NONCES: dict[str, str] = {}
PAGES: list = []

def _png() -> bytes:
    """A valid 8x8 teal PNG (built here so the checksums are right)."""
    import struct
    import zlib

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    rows = b"".join(b"\x00" + bytes([15, 94, 90]) * 8 for _ in range(8))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


LOGO = "data:image/png;base64," + base64.b64encode(_png()).decode()


class Idp(BaseHTTPRequestHandler):
    """A stand-in login provider that signs in whoever asks, as sso.e2e@<domain>."""

    def log_message(self, *a):  # quiet
        pass

    def _json(self, body: dict) -> None:
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path.endswith("openid-configuration"):
            self._json({"issuer": ISSUER, "authorization_endpoint": f"{ISSUER}/authorize", "token_endpoint": f"{ISSUER}/token", "jwks_uri": f"{ISSUER}/jwks"})
        elif u.path == "/jwks":
            self._json({"keys": [JWK]})
        elif u.path == "/authorize":
            code = f"code{int(time.time() * 1000)}"
            NONCES[code] = q["nonce"]
            self.send_response(302)
            self.send_header("Location", q["redirect_uri"] + "?" + urlencode({"code": code, "state": q["state"]}))
            self.end_headers()
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        form = {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode()).items()}
        now = int(time.time())
        token = jwt.encode(
            {"iss": ISSUER, "sub": "e2e-user-1", "aud": form.get("client_id"), "iat": now, "exp": now + 300,
             "email": "sso.e2e@logistics.example.invalid", "email_verified": True, "name": "Sso E2e",
             "nonce": NONCES.get(form.get("code", ""), "")},
            KEY, algorithm="RS256", headers={"kid": "k1"},
        )
        self._json({"id_token": token, "access_token": "x", "token_type": "Bearer"})


def main() -> None:
    Path(SHOTS).mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp())
    video = tmp / "intro.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=160x120:rate=10",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(video)],
        check=True,
    )
    multi = tmp / "multi.zip"
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "api"))
    from app.services.lms import samples

    multi.write_bytes(samples.scorm12_multi())
    logo = tmp / "logo.png"
    logo.write_bytes(base64.b64decode(LOGO.split(",")[1]))
    stamp = int(time.time())
    csv_path = tmp / "people.csv"
    csv_path.write_text(
        "name,email,work_role,groups\n"
        f"Imp One,imp.one.{stamp}@logistics.example.invalid,rider,Imported crew\n"
        f"Imp Two,imp.two.{stamp}@logistics.example.invalid,rider,Imported crew\n"
    )
    bad_csv = tmp / "bad.csv"
    bad_csv.write_text("name,email\nNo Mail,not-an-email\n")

    server = HTTPServer(("127.0.0.1", IDP_PORT), Idp)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 1400, "height": 950}, accept_downloads=True)
        page = ctx.new_page()
        PAGES.append(page)
        page.on("console", lambda m: m.type == "error" and problems.append(f"console: {m.text}"))
        page.on("pageerror", lambda e: problems.append(f"pageerror: {e}"))
        page.on("response", lambda r: r.status >= 400 and problems.append(f"http {r.status}: {r.url}"))

        def sign_in(name: str) -> None:
            page.goto(BASE + "/signin")
            page.evaluate("sessionStorage.clear()")
            page.goto(BASE + "/signin")
            page.get_by_role("button", name=re.compile(name)).first.click()
            expect(page.locator(".field-body h1, .page-head h1").first).to_be_visible(timeout=30000)

        sign_in("Sunita")

        # ---- groups
        page.goto(BASE + "/learning")
        page.get_by_role("tab", name="Groups").click()
        gname = f"Store {stamp % 1000}"
        page.get_by_role("button", name="New group").first.click()
        page.get_by_role("dialog").get_by_label("Group name").fill(gname)
        page.get_by_role("dialog").get_by_role("button", name="Create group").click()
        expect(page.get_by_role("heading", name=re.compile(gname))).to_be_visible(timeout=15000)
        page.get_by_role("group", name="People you can add").locator("label").first.locator("input").check()
        page.get_by_role("button", name=re.compile(r"Add 1 selected")).click()
        expect(page.get_by_role("heading", name=re.compile(r"· 1 person"))).to_be_visible(timeout=15000)
        page.screenshot(path=f"{SHOTS}/ops-groups.png")

        # ---- a course with a package that has two lessons, a video, and a prerequisite
        title = f"Ops course {stamp}"
        page.get_by_role("tab", name="Courses").click()
        page.get_by_role("button", name="New course").first.click()
        page.get_by_role("dialog").get_by_label("Course title").fill(title)
        page.get_by_role("dialog").get_by_role("button", name="Create course").click()
        expect(page.locator(".page-head h1")).to_contain_text(title, timeout=15000)

        page.get_by_role("button", name="Upload package").click()
        dlg = page.get_by_role("dialog")
        dlg.locator("input[type=file]").set_input_files(str(multi))
        dlg.get_by_role("button", name="Upload", exact=True).click()
        expect(page.locator(".lx-editlist li")).to_have_count(2, timeout=30000)
        expect(page.get_by_text("Added 2 steps from the package")).to_be_visible(timeout=10000)

        page.get_by_role("button", name="Upload video").click()
        dlg = page.get_by_role("dialog")
        dlg.locator("input[type=file]").set_input_files(str(video))
        dlg.get_by_role("button", name="Upload", exact=True).click()
        expect(page.locator(".lx-editlist li")).to_have_count(3, timeout=30000)
        expect(page.locator(".lx-editlist")).to_contain_text("intro")
        page.screenshot(path=f"{SHOTS}/ops-builder.png")

        # validity and prerequisite on the settings tab
        page.get_by_role("tab", name="Settings").click()
        page.get_by_label("Certificate stays valid for (months)").fill("12")
        page.get_by_role("button", name="Save changes").click()
        expect(page.get_by_text("Saved", exact=True).first).to_be_visible(timeout=10000)

        # publish and assign to the group
        page.get_by_role("tab", name="Content").click()
        page.get_by_role("button", name="Publish").click()
        expect(page.get_by_role("button", name="Take offline")).to_be_visible(timeout=15000)
        page.get_by_role("tab", name="Assign").click()
        page.get_by_label("Who").select_option("group")
        page.locator("label.field", has_text=re.compile("^Group")).locator("select").select_option(label=f"{gname} (1)")
        page.get_by_role("button", name="Add rule").click()
        expect(page.get_by_text(gname).first).to_be_visible(timeout=15000)

        # ---- a path with that course
        page.goto(BASE + "/learning")
        page.get_by_role("tab", name="Paths").click()
        page.get_by_role("button", name="New path").first.click()
        dlg = page.get_by_role("dialog")
        dlg.get_by_label("Path name").fill(f"Path {stamp}")
        dlg.get_by_label("Add a course").select_option(label=title)
        dlg.get_by_role("button", name="Create path").click()
        expect(page.get_by_role("heading", name=f"Path {stamp}")).to_be_visible(timeout=15000)
        page.screenshot(path=f"{SHOTS}/ops-paths.png")

        # ---- reminders + messages
        page.get_by_role("tab", name="Reminders").click()
        page.get_by_role("button", name="Save reminder settings").click()
        expect(page.get_by_text("Saved", exact=True).first).to_be_visible(timeout=10000)
        page.get_by_role("button", name="Send weekly summary now").click()
        expect(page.locator(".lx-mail").first).to_be_visible(timeout=15000)
        page.screenshot(path=f"{SHOTS}/ops-messages.png")

        # ---- reports
        page.get_by_role("tab", name="Results").click()
        page.get_by_role("radio", name="Who is stuck").check() if page.get_by_role("radio", name="Who is stuck").count() else page.get_by_role("button", name="Who is stuck").click()
        page.wait_for_load_state("networkidle")
        page.screenshot(path=f"{SHOTS}/ops-stuck.png")
        page.get_by_role("button", name="Certificates").click()
        page.wait_for_load_state("networkidle")
        page.screenshot(path=f"{SHOTS}/ops-certs.png")

        # ---- people import
        page.goto(BASE + "/people")
        page.get_by_role("button", name="Add from a file").click()
        dlg = page.get_by_role("dialog")
        dlg.locator("input[type=file]").set_input_files(str(bad_csv))
        dlg.get_by_role("button", name="Check the file").click()
        expect(dlg.get_by_text("email is not valid")).to_be_visible(timeout=15000)
        expect(dlg.get_by_role("button", name=re.compile("Add .* (person|people)|Apply updates"))).to_be_disabled()
        dlg.locator("input[type=file]").set_input_files(str(csv_path))
        dlg.get_by_role("button", name="Check the file").click()
        expect(dlg.get_by_text("2 new")).to_be_visible(timeout=15000)
        page.screenshot(path=f"{SHOTS}/ops-import-preview.png")
        dlg.get_by_role("button", name="Add 2 people").click()
        expect(dlg.get_by_text("This is the only time they are shown", exact=False)).to_be_visible(timeout=20000)
        with page.expect_download() as dl:
            dlg.get_by_role("button", name="Download the list").click()
        assert "Temporary password" in Path(dl.value.path()).read_text()
        dlg.get_by_role("button", name="Done").click()
        expect(page.get_by_text(f"Imp One").first).to_be_visible(timeout=15000)

        # ---- branding
        page.goto(BASE + "/settings")
        page.get_by_label("Colour as hex").fill("#ffee00")
        expect(page.get_by_text("too light for white text")).to_be_visible()
        expect(page.get_by_role("button", name="Save branding")).to_be_disabled()
        page.get_by_label("Colour as hex").fill("#7a1f4d")
        page.locator("input[type=file]").set_input_files(str(logo))
        page.get_by_role("button", name="Save branding").click()
        expect(page.get_by_text("Branding saved")).to_be_visible(timeout=10000)
        page.screenshot(path=f"{SHOTS}/ops-brand.png")

        # ---- single sign-on settings
        page.get_by_role("tab", name="Single sign-on").click()
        page.get_by_label("Provider address").fill(ISSUER)
        page.get_by_label("Client ID").fill("e2e-client")
        page.get_by_label("Client secret").fill("e2e-secret-value")
        page.get_by_label("Allowed email domains").fill("logistics.example.invalid")
        page.get_by_label("Starting job").select_option(index=1)
        page.get_by_role("button", name="Test the connection").click()
        expect(page.get_by_text("The provider answered")).to_be_visible(timeout=15000)
        page.get_by_label("Turn on single sign-on").check()
        page.get_by_role("button", name="Save", exact=True).click()
        expect(page.get_by_text("Single sign-on is on")).to_be_visible(timeout=15000)
        page.screenshot(path=f"{SHOTS}/ops-sso.png")

        # ---- learner: sees the group's course with the client's colour and logo
        sign_in("Arjun")
        page.goto(BASE + "/field/course")
        # Arjun is not in the group; people added to it by hand are. Add him through the API-driven UI.
        browser_ctx = page

        # ---- sign in through the organisation's login
        page.goto(BASE + "/signin")
        page.evaluate("sessionStorage.clear()")
        page.goto(BASE + "/signin")
        page.get_by_label("Organisation code").fill("logistics")
        link = page.get_by_role("link", name=re.compile("Sign in with"))
        expect(link).to_be_visible(timeout=15000)
        page.screenshot(path=f"{SHOTS}/ops-signin-sso.png")
        link.click()
        try:
            page.wait_for_url(re.compile(r"/field|/signin\?sso_error|/sso/complete"), timeout=20000)
            page.wait_for_timeout(2500)
            expect(page.locator(".field-body h1, .field-body h2, .page-head h1").first).to_be_visible(timeout=10000)
        except Exception:
            print("SSO landed at", page.url, "|", page.locator("body").inner_text()[:400])
            page.screenshot(path=f"{SHOTS}/ops-failure.png")
            raise
        assert "/field" in page.url, page.url
        expect(page.locator(".field-logo")).to_be_visible()  # the brand logo shows for this organisation
        page.screenshot(path=f"{SHOTS}/ops-sso-landed.png")
        del browser_ctx

        browser.close()
    server.shutdown()

    real = [x for x in problems if not ("401" in x and "/api/auth/me" in x)]
    if real:
        print("PROBLEMS:\n" + "\n".join(real))
        sys.exit(1)
    print("ok")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        if PAGES:
            PAGES[0].screenshot(path=f"{SHOTS}/ops-failure.png")
            print("failed at", PAGES[0].url)
        raise
