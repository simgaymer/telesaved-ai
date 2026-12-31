"""Opens every page of the web interface in a real browser (Epic 7, Story 7.2).

Each page must show its own content without console errors, exceptions or failed requests to
TeleSaved. The browser can reach no other host, so a page that needs the internet fails (Story 7.3).
Synthetic data only. Uses the installed Chrome through Playwright, in a fresh profile;
skipped when either is missing, except in CI, where that is a failure.
"""

import asyncio
import os
import shutil
import time
from urllib.parse import quote

import pytest
from conftest import build_web_app, remove_served_file
from pinned import SETUP_CODE

import telesaved.oidc as oidc_mod
from test_oidc import CLIENT_ID, CLIENT_SECRET, idp  # noqa: F401 (idp is a fixture)

IN_CI = bool(os.environ.get("CI"))
if not IN_CI:
    pytest.importorskip("playwright", reason="pip install -r requirements-dev.txt to run the browser tests")

VIDEO = "zz-browser/synthetic__clip #1.mp4"
VIDEO_NAME = "synthetic__clip #1.mp4"
PASSWORD = "correct-horse-1"

# Sidebar label -> (address, text only that page shows). A sidebar entry missing here fails the test.
PAGES = {
    "Library": ("#/library", VIDEO_NAME),
    "Watch Later": ("#/watch-later", VIDEO_NAME),
    "Personal": ("#/personal", VIDEO_NAME),
    "Collections": ("#/collections", "📂 Collections"),
    "Trash": ("#/trash", "🗑 Trash"),
    "Downloads": ("#/downloads", "⬇ Downloads"),
    "Jobs": ("#/jobs", "⚙ Jobs"),
    "Dashboard": ("#/admin/dashboard", "Total Videos"),
    "Sources": ("#/admin/sources", "Add from Telegram"),
    "Review Studio": ("#/admin/review", VIDEO_NAME),
    "Tag Management": ("#/admin/tags", "AI Tag Studio"),
    "Users & Groups": ("#/admin/users", "zzadmin"),
    "Identity": ("#/admin/identity", "Issuer URL"),
    "System": ("#/admin/system", "Browser playback copies"),
    "Logs": ("#/admin/logs", "Audit Log"),
}
# Buttons that switch tabs inside a page -> text only that tab shows.
INNER_TABS = {
    "Tag Management": {
        "Suggestions": "No pending suggestions",
        "Learning": "Trains a small model per tag",
        "Scoring": "Full rescore",
        "Display mappings": "Which display tag each NudeNet signal value shows as",
        "Prepare for learning": "Prepare your library for learning",
    },
    "Logs": {"Feedback": "zz synthetic feedback", "Audit Log": "zz.synthetic"},
}
DETAIL_TABS = {
    "Tags": "Applied tags",
    "Audio": "No transcript yet",
    "Scenes": "Synthetic opening",
    "Similar": "No similar videos found",
    "Info": "Hash (SHA256)",
}


class Watcher:
    """Collects everything that went wrong in a browser tab, labelled with the page it happened on."""

    def __init__(self, page, origin):
        self.where, self.problems = "start", []
        self.running, self.changed = set(), time.monotonic()
        page.on("request", lambda r: self._track(self.running.add, r))
        page.on("requestfinished", lambda r: self._track(self.running.discard, r))
        page.on("requestfailed", lambda r: self._track(self.running.discard, r))
        page.on("pageerror", lambda e: self._add(f"exception: {e}"))
        page.on("console", lambda m: m.type == "error" and self._add(f"console error: {m.text}"))
        page.on("response", lambda r: r.url.startswith(origin) and r.status >= 400
                and self._add(f"HTTP {r.status}: {r.request.method} {r.url[len(origin):]}"))
        # Leaving a page cancels its running requests, which is not a failure.
        page.on("requestfailed", lambda r: "ERR_ABORTED" not in (r.failure or "")
                and self._add(f"request failed: {r.url} ({r.failure})"))

    def _add(self, text):
        self.problems.append(f"[{self.where}] {text}")

    def _track(self, change, request):
        change(request)
        self.changed = time.monotonic()

    async def settled(self):
        """Wait until no request has run for half a second.

        Playwright's "networkidle" can't do this: it happens once per document, not per #/page.
        """
        deadline = time.monotonic() + 15
        while self.running or time.monotonic() - self.changed < 0.5:
            assert time.monotonic() < deadline, f"[{self.where}] still loading: {[r.url for r in self.running]}"
            await asyncio.sleep(0.05)


@pytest.fixture
async def chrome():
    from playwright.async_api import Error, async_playwright

    async with async_playwright() as p:
        try:
            browser = await p.chromium.launch(channel="chrome", args=[
                "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1"])
        except Error as e:
            if IN_CI:
                raise
            pytest.skip(f"Chrome is not available: {str(e).splitlines()[0]}")
        yield browser
        await browser.close()


@pytest.fixture
async def site(aiohttp_server, app_module, fresh_auth, monkeypatch):
    """The real app on a local port, as a configured server."""
    monkeypatch.setattr(app_module, "api_id", 1)
    monkeypatch.setattr(app_module, "api_hash", "synthetic")
    monkeypatch.setattr(app_module, "CONFIG_MISSING", False)
    server = await aiohttp_server(build_web_app(app_module))
    return str(server.make_url("")).rstrip("/")


@pytest.fixture
async def tab(chrome, site):
    page = await chrome.new_page()
    page.set_default_timeout(15000)
    page.watcher = Watcher(page, site)
    return page


@pytest.fixture
async def library(app_module, monkeypatch):
    """One synthetic video with everything the pages can show."""
    app = app_module
    files = {
        os.path.join(app.get_download_directory(), VIDEO): b"\x00synthetic",
        app.thumb_abs_path_for_file(VIDEO): b"\xff\xd8synthetic",
        app.preview_abs_path_for_file(VIDEO): b"GIF89a synthetic",
        app.scene_abs_path_for_file(VIDEO, 1): b"\xff\xd8synthetic",
        os.path.join(app.FRAME_PATH, VIDEO_NAME, "frame_001.jpg"): b"\xff\xd8synthetic",
    }
    for path, data in files.items():
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)
    monkeypatch.setattr(app, "probe_media_info", lambda path: {
        "container": "mp4", "video_codec": "h264", "audio_codec": "aac", "width": 640, "height": 360,
        "pix_fmt": "yuv420p", "browser_support": "ok"})
    monkeypatch.setattr(app._playback, "detect_encoders", lambda *a, **k: {"libx264": True})
    monkeypatch.setitem(app.feedback_data, "history", [{"message": "zz synthetic feedback", "path": VIDEO}])
    app.tags[VIDEO] = ["Clip"]
    app.scores_store[VIDEO] = {"Clip": 0.42}
    app.metadata_store[VIDEO] = {
        "source_ref": "me",
        "rule_review_flags": [{"rule_id": "zz", "rule_name": "zz", "flagged_at": "x"}],
        "watch_later": True, "favorite": True, "rating": 4,
        "scene_timeline": {"scene_count": 1, "scenes": [
            {"index": 1, "time": 0.0, "time_human": "0:00", "duration_human": "0:05", "title": "Synthetic opening",
             "thumbnail_file": app.scene_rel_path_for_file(VIDEO, 1), "thumbnail_url": app.scene_url_for_file(VIDEO, 1)}]},
    }
    yield VIDEO
    for store in (app.tags, app.scores_store, app.metadata_store):
        store.pop(VIDEO, None)
    for path in files:
        await remove_served_file(path)
    shutil.rmtree(os.path.join(app.FRAME_PATH, VIDEO_NAME), ignore_errors=True)


async def sign_in(tab, site, make_user):
    token = make_user("Admin", username="zzadmin", password=PASSWORD)
    await tab.context.add_cookies([{"name": "telesaved_auth_token", "value": token, "url": site}])
    await tab.goto(site + "/")
    await tab.locator(".sidebar").wait_for()


async def show(tab, name, text, area=".main"):
    """Wait for the page's own text, then for its requests to finish."""
    try:
        await tab.locator(area).get_by_text(text).first.wait_for()
    except Exception:
        # A crash empties the whole window, so report now: later pages would only repeat it.
        place = tab.locator(area)
        shown = (await (place if await place.count() else tab.locator("body")).inner_text())[:300]
        tab.watcher.problems.append(f"[{name}] never showed {text!r}; the window shows: {shown!r}")
        report(tab)
    await tab.watcher.settled()


def finished(tab, address):
    """Wait for a request that the block starts."""
    return tab.expect_event("requestfinished", lambda r: address in r.url)


def report(tab):
    assert not tab.watcher.problems, "\n" + "\n".join(tab.watcher.problems)


async def click_tabs(tab, name, buttons, expected):
    for label, text in expected.items():
        tab.watcher.where = f"{name} > {label}"
        await buttons.filter(has_text=label).first.click()
        await show(tab, tab.watcher.where, text)


async def test_every_page_opens_without_errors(tab, site, library, make_user, app_module):
    app_module.append_audit_log("zzadmin", "zz.synthetic", "synthetic audit entry")
    await sign_in(tab, site, make_user)
    nav = tab.locator(".sidebar button.nav-item")
    labels = [text.split("\n")[-1].strip() for text in await nav.all_inner_texts()]
    assert sorted(labels) == sorted([*PAGES, "Change password", "Sign Out"]), "the sidebar and PAGES differ: add the new page to PAGES"

    for name, (address, text) in PAGES.items():
        tab.watcher.where = name
        await nav.filter(has_text=name).first.click()
        assert tab.url == f"{site}/{address}"
        await show(tab, name, text)
        await click_tabs(tab, name, tab.locator(".main button.btn-sm"), INNER_TABS.get(name, {}))
    report(tab)


async def test_a_video_opens_with_all_its_tabs(tab, site, library, make_user):
    await sign_in(tab, site, make_user)
    tab.watcher.where = "video"
    await tab.locator(".vcard-title").first.click()  # the middle of a card holds Open and Delete
    await show(tab, "video", "Applied tags")
    buttons = tab.locator(".detail-tab")
    assert await buttons.all_inner_texts() == list(DETAIL_TABS), "add the new tab to DETAIL_TABS"
    await click_tabs(tab, "video", buttons, DETAIL_TABS)
    # The address opens the same video directly, as a bookmark does.
    await tab.reload()
    await show(tab, "video by address", VIDEO_NAME)
    report(tab)


async def test_video_plays(tab, site, library, make_user, app_module):
    """In the Review Studio player, and opened on its own as the Open button does."""
    shutil.copy(os.path.join(os.path.dirname(__file__), "data", "synthetic.mp4"),
                os.path.join(app_module.get_download_directory(), VIDEO))
    await sign_in(tab, site, make_user)
    playing = "async v => { v.muted = true; await v.play(); return v.videoWidth; }"
    tab.watcher.where = "Review Studio player"
    await tab.goto(site + "/#/admin/review")
    await show(tab, "Review Studio player", VIDEO_NAME)
    if not await tab.locator("video").count():
        await tab.locator(".main").get_by_text(VIDEO_NAME).first.click()
    assert await tab.locator("video").evaluate(playing) == 64
    tab.watcher.where = "video in its own tab"
    await tab.goto(f"{site}/files/{quote(VIDEO)}")
    assert await tab.locator("video").evaluate(playing) == 64
    report(tab)


async def test_single_sign_on(tab, site, app_module, make_user, idp):
    """The whole trip: the button, the identity provider on another address, and back, signed in."""
    make_user("Admin", username="root")
    oidc_mod._bind({})
    app_module.oidc_update_settings({
        "enabled": True, "issuer": idp.issuer, "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
        "group_mappings": {"admins": ["Admin"]}, "default_groups": ["Users"], "public_base_url": site})
    try:
        tab.watcher.where = "single sign-on"
        await tab.goto(site + "/")
        await tab.locator('a[href="/api/auth/oidc/login"]').click()
        await tab.get_by_text("Continue").click()
        await tab.locator(".sidebar").get_by_text("alice").wait_for()
        await tab.watcher.settled()
        report(tab)
    finally:
        oidc_mod._bind({})


async def test_an_upgrade_shows_at_the_next_visit(tab, site, app_module, monkeypatch, tmp_path):
    script = tmp_path / "app.js"
    monkeypatch.setattr(app_module, "APP_JS_FILE", str(script))
    for version in ("old", "newer"):
        script.write_text(f"document.title = 'zz {version}'")
        os.utime(script, (1.6e9, 1.6e9))  # without Cache-Control, browsers reuse old files unasked
        await tab.goto("about:blank")
        await tab.goto(site + "/")
        assert await tab.title() == f"zz {version}"


async def test_sign_in_and_out(tab, site, library, make_user):
    make_user("Admin", username="zzadmin", password=PASSWORD)
    tab.watcher.where = "sign in"
    await tab.goto(site + "/")
    await tab.locator("input[autocomplete=username]").fill("zzadmin")
    await tab.locator("input[autocomplete=current-password]").fill(PASSWORD)
    await tab.get_by_role("button", name="Sign In").click()
    await show(tab, "sign in", VIDEO_NAME)
    tab.watcher.where = "sign out"
    await tab.get_by_role("button", name="Sign Out").click()
    await show(tab, "sign out", "Password", area=".login-card")
    report(tab)


async def test_privacy_pin(tab, site, library, make_user, app_module, monkeypatch):
    """Set a PIN, lock, get locked out, end the wait with the password, and unlock."""
    monkeypatch.setitem(app_module.settings_data, "privacy", {})
    await sign_in(tab, site, make_user)
    tab.watcher.where = "PIN settings"
    await tab.goto(site + "/#/admin/system")
    await tab.get_by_label("Lock TeleSaved with a PIN").check()
    await tab.get_by_label("PIN (at least 4 characters)").fill("2580")
    await tab.get_by_label("Repeat the PIN").fill("2581")
    await tab.get_by_role("button", name="Save PIN settings").click()
    await show(tab, "PIN settings", "The two PINs don't match")
    await tab.get_by_label("Repeat the PIN").fill("2580")
    await tab.get_by_role("button", name="Save PIN settings").click()
    await show(tab, "PIN settings", "PIN lock is on")
    report(tab)

    tab.watcher.where = "lock screen"
    await tab.locator(".sidebar button.nav-item").filter(has_text="Lock").click()
    pin, card = tab.get_by_label("PIN", exact=True), tab.locator(".login-card")
    await pin.wait_for()
    assert await tab.locator(".sidebar").count() == 0
    for n in range(5):
        await pin.fill("0000")
        await tab.get_by_role("button", name="Unlock").click()
        await card.get_by_text("Incorrect PIN" if n < 4 else "Too many wrong PINs. Try again in").wait_for()
        await tab.watcher.settled()
    assert await pin.is_disabled()
    await tab.reload()  # the wait is the server's, so a reload doesn't end it
    await card.get_by_text("Too many wrong PINs. Try again in").wait_for()
    await tab.get_by_label("Your TeleSaved password").fill(PASSWORD)
    await tab.get_by_role("button", name="End the wait").click()
    await card.get_by_text("You can try the PIN again.").wait_for()
    await pin.fill("2580")
    await tab.get_by_role("button", name="Unlock").click()
    await show(tab, "unlocked", "Privacy PIN")
    assert "telesaved_privacy_token" not in await tab.evaluate("document.cookie")
    refused = [p for p in tab.watcher.problems if "403" in p]
    assert len(refused) == len(tab.watcher.problems) == 10, tab.watcher.problems  # response + console, 5 wrong PINs
    tab.watcher.problems.clear()

    # A refused request brings the lock screen back, and no activity does too.
    app_module.PRIVACY_SESSION_TOKENS.clear()
    async with finished(tab, "/api/library"), finished(tab, "/api/sources"):  # both are refused
        await tab.goto(site + "/#/library")
    await pin.wait_for()
    tab.watcher.problems.clear()
    await tab.clock.install()
    await pin.fill("2580")
    # Let the library finish loading: a request still running when the lock comes is rightly refused.
    async with finished(tab, "/api/sources"), finished(tab, "/thumbs/"):
        await tab.get_by_role("button", name="Unlock").click()
    await tab.locator(".sidebar").wait_for()
    await tab.clock.fast_forward(14 * 60000)
    assert await tab.locator(".sidebar").count() == 1
    await tab.clock.fast_forward(2 * 60000)
    await pin.wait_for()
    assert not app_module.PRIVACY_SESSION_TOKENS
    report(tab)


async def test_change_your_own_password(tab, site, library, make_user, app_module):
    await sign_in(tab, site, make_user)
    elsewhere, _ = app_module.create_auth_session("zzadmin")
    tab.watcher.where = "change password"
    await tab.locator(".sidebar").get_by_text("Change password").click()
    dialog = tab.get_by_role("dialog", name="Change your password")
    save = dialog.get_by_role("button", name="Save password")
    new, again = dialog.get_by_label("New password (at least 8 characters)"), dialog.get_by_label("Repeat the new password")
    await new.fill("zz-new-pass-1")
    await again.fill("zz-new-pass-2")
    assert await save.is_disabled()  # the current password is missing
    await dialog.get_by_label("Current password").fill("zz-wrong-1")
    await save.click()
    await dialog.get_by_text("The two new passwords don't match").wait_for()
    report(tab)

    await again.fill("zz-new-pass-1")
    await save.click()
    await dialog.get_by_text("The current password is wrong").wait_for()
    problems = tab.watcher.problems
    assert len(problems) == 2 and all("403" in p for p in problems), problems  # response + console
    problems.clear()
    assert elsewhere in app_module.AUTH_SESSIONS

    await dialog.get_by_label("Current password").fill(PASSWORD)
    await save.click()
    await tab.get_by_text("Password changed").wait_for()
    assert await dialog.count() == 0
    assert elsewhere not in app_module.AUTH_SESSIONS
    await tab.reload()  # still signed in here
    await show(tab, "change password", VIDEO_NAME)
    await tab.get_by_role("button", name="Sign Out").click()
    await tab.locator("input[autocomplete=username]").fill("zzadmin")
    await tab.locator("input[autocomplete=current-password]").fill("zz-new-pass-1")
    await tab.get_by_role("button", name="Sign In").click()
    await show(tab, "sign in with the new password", VIDEO_NAME)
    report(tab)


async def test_set_a_users_password(tab, site, make_user, app_module):
    pete = make_user("Users", username="pete")
    for name, backend in [("zzldap", "ldap"), ("zzsso", "oidc")]:
        make_user("Users", username=name)
        app_module.auth_data["users"][name].update(auth_backend=backend, password_hash="", password_salt="")
    await sign_in(tab, site, make_user)
    tab.watcher.where = "set password"
    await tab.goto(site + "/#/admin/users")
    await show(tab, "set password", "zzsso")
    # Only the local users, pete and zzadmin; LDAP and single sign-on passwords live elsewhere.
    buttons = tab.locator(".main").get_by_role("button", name="Set password")
    assert await buttons.count() == 2
    await buttons.first.click()
    dialog = tab.get_by_role("dialog", name="Set a password for pete")
    assert await dialog.get_by_label("Current password").count() == 0
    await dialog.get_by_label("New password (at least 8 characters)").fill("zz-new-pass-1")
    await dialog.get_by_label("Repeat the new password").fill("zz-new-pass-1")
    await dialog.get_by_role("button", name="Save password").click()
    await tab.get_by_text("New password set for pete").wait_for()
    assert await dialog.count() == 0
    assert pete not in app_module.AUTH_SESSIONS
    assert app_module.verify_password("zz-new-pass-1", app_module.auth_data["users"]["pete"])
    report(tab)


@pytest.mark.parametrize("backend", ["ldap", "oidc"])
async def test_no_password_change_for_passwords_kept_elsewhere(tab, site, library, make_user, app_module, backend):
    token = make_user("Admin", username="zzelse")
    app_module.auth_data["users"]["zzelse"].update(auth_backend=backend, password_hash="", password_salt="")
    await tab.context.add_cookies([{"name": "telesaved_auth_token", "value": token, "url": site}])
    await tab.goto(site + "/")
    await show(tab, "library", VIDEO_NAME)
    assert await tab.locator(".sidebar").get_by_text("Change password").count() == 0
    report(tab)


async def test_network_addresses(tab, site, make_user, app_module, monkeypatch):
    listener = app_module._listen.Listener("", "TELESAVED_BIND_HOST", 8080)
    listener.active = ["0.0.0.0"]
    monkeypatch.setattr(app_module, "LISTENER", listener)
    await sign_in(tab, site, make_user)
    await tab.goto(site + "/#/admin/system")
    await show(tab, "all addresses", "All IPv4 addresses of this server")
    await tab.get_by_text("Before you invite friends, limit this").wait_for()

    listener = app_module._listen.Listener(["127.0.0.1", "192.0.2.10", "oops"], "bind_host in config.json", 8080)
    listener.active = ["127.0.0.1"]
    monkeypatch.setattr(app_module, "LISTENER", listener)
    await tab.reload()
    await show(tab, "chosen addresses", "Not available, still trying: 192.0.2.10")
    await tab.get_by_text("Not an IP address: oops").wait_for()
    assert await tab.get_by_text("Before you invite friends").count() == 0
    report(tab)


async def test_first_run_creates_the_admin_account(tab, site):
    tab.watcher.where = "first run"
    await tab.goto(site + "/")
    await show(tab, "first run", "create your admin account", area=".login-card")
    await tab.locator("input[autocomplete=username]").fill("zzadmin")
    await tab.locator("input[autocomplete=new-password]").fill(PASSWORD)
    create = tab.get_by_role("button", name="Create Account & Sign In")
    assert await create.is_disabled()
    await tab.get_by_label("Setup code").fill("WRONG-CODES")
    await create.click()
    await show(tab, "first run", "Wrong setup code", area=".login-card")
    problems = tab.watcher.problems
    assert problems and all("403" in p for p in problems), problems
    problems.clear()
    await tab.get_by_label("Setup code").fill(SETUP_CODE)
    await create.click()
    await tab.locator(".sidebar").wait_for()
    await tab.watcher.settled()
    report(tab)


async def test_setup_wizard(tab, site, app_module, monkeypatch, tmp_path):
    """The whole wizard: a folder that can't be used, a reload, then a second try that works."""
    monkeypatch.setattr(app_module, "CONFIG_MISSING", True)
    monkeypatch.setattr(app_module, "SETUP_SAVED", False)
    monkeypatch.setattr(app_module, "CONFIG_FILE", str(tmp_path / "config.json"))
    (tmp_path / "file").write_text("")

    async def fill_in(folder, account_heading):
        await tab.goto(site + "/")
        await show(tab, "setup wizard", "Welcome to TeleSaved AI", area=".wizard-card")
        await tab.get_by_role("button", name="Get Started").click()
        await tab.get_by_placeholder("12345678", exact=True).fill("1")
        await tab.get_by_placeholder("abc123...").fill("synthetic")
        await tab.get_by_role("button", name="Skip validation").click()
        await show(tab, "setup wizard", "Media Storage Path", area=".wizard-card")
        path = tab.locator(".wizard-card input")
        assert await path.input_value() == app_module.BASE_PATH
        await path.fill(str(folder))
        await tab.get_by_role("button", name="Next").click()
        await show(tab, "setup wizard", account_heading, area=".wizard-card")
        await tab.locator("input[autocomplete=username]").fill("zzadmin")
        await tab.locator("input[autocomplete=new-password]").fill(PASSWORD)
        code = tab.get_by_label("Setup code")
        if account_heading == "Create Admin Account":
            await code.fill(SETUP_CODE)
        else:
            assert await code.count() == 0
        await tab.get_by_role("button", name="Complete Setup").click()

    tab.watcher.where = "setup wizard"
    await fill_in(tmp_path / "file" / "data", "Create Admin Account")
    await show(tab, "setup wizard", "Can't create the folder", area=".wizard-card")
    problems = tab.watcher.problems
    assert len(problems) == 2 and "HTTP 400: POST /api/setup/save" in " ".join(problems), problems
    problems.clear()

    # Someone who isn't signed in, such as after a restart, has to sign in before the wizard goes on.
    await tab.context.clear_cookies()
    await tab.goto(site + "/")
    await show(tab, "setup wizard", "Sign In", area=".login-card")
    assert await tab.locator(".wizard-card").count() == 0
    await tab.locator("input[autocomplete=username]").fill("zzadmin")
    await tab.locator("input[autocomplete=current-password]").fill(PASSWORD)
    await tab.get_by_role("button", name="Sign In").click()
    await fill_in(tmp_path / "data", "Sign In as Admin")
    await show(tab, "setup wizard", "Settings saved", area=".wizard-card")
    assert (tmp_path / "config.json").exists() and (tmp_path / "data" / "auth.json").exists()
    await tab.reload()
    await show(tab, "setup wizard", "Settings saved", area=".wizard-card")

    # What a restart changes; the page notices by itself.
    monkeypatch.setattr(app_module, "CONFIG_MISSING", False)
    monkeypatch.setattr(app_module, "SETUP_SAVED", False)
    await tab.locator(".sidebar").wait_for()
    await tab.watcher.settled()
    report(tab)
