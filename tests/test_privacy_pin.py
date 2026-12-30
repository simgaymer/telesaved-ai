"""The privacy PIN: lockouts, the unlock cookie, and what stays closed while locked. Synthetic data only."""

import hashlib

import pytest

import telesaved.signin_limits as limits
from test_rbac_http import _cookie_attrs

PIN = "2580"
PASSWORD = "synthetic-pass-1"
COOKIE = "telesaved_privacy_token"


def _set_cookie_headers(resp):
    return [h for h in resp.headers.getall("Set-Cookie", []) if h.startswith(f"{COOKIE}=")]


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


# ── Limiter ───────────────────────────────────────────────────────────────────

def test_fifth_wrong_pin_locks_and_the_wait_doubles_up_to_an_hour(clock):
    limiter = limits.PinLimiter(clock)
    waits = []
    for _ in range(14):
        waits.append(limiter.record_failure("zzkim"))
        assert limiter.retry_after("zzkim") == waits[-1]
        clock.now += waits[-1]
        assert limiter.retry_after("zzkim") == 0
    assert waits == [0, 0, 0, 0, 60, 120, 240, 480, 960, 1920, 3600, 3600, 3600, 3600]
    assert limiter.retry_after("zzlee") == 0


def test_wrong_pins_are_forgotten_after_a_day_without_one(clock):
    limiter = limits.PinLimiter(clock)
    for _ in range(4):
        limiter.record_failure("zzkim")
    clock.now += 24 * 3600
    assert limiter.record_failure("zzkim") == 0
    for _ in range(3):
        assert limiter.record_failure("zzkim") == 0
    assert limiter.record_failure("zzkim") == 60


# ── Routes ────────────────────────────────────────────────────────────────────

@pytest.fixture
def locked(client, app_module, monkeypatch, clock):
    """PIN lock on. Returns call(method, path, session, unlock token=None, **json)."""
    monkeypatch.setattr(app_module._auth, "hash_password", lambda password, salt=None: (
        salt or "zzsalt", hashlib.sha256(f"{salt or 'zzsalt'}{password}".encode()).hexdigest()))
    monkeypatch.setattr(app_module, "save_settings", lambda: None)
    salt, digest = app_module.privacy_hash_pin(PIN)
    monkeypatch.setitem(app_module.settings_data, "privacy", {"enabled": True, "pin_salt": salt, "pin_hash": digest})
    monkeypatch.setattr(app_module.PIN_LIMITER, "clock", clock)
    app_module.PRIVACY_SESSION_TOKENS.clear()

    async def call(method, path, session, unlock="", headers=None, **body):
        client.session.cookie_jar.clear()
        return await client.request(method, path, json=body or None, headers={
            "Cookie": f"telesaved_auth_token={session}; {COOKIE}={unlock}", **(headers or {})})

    yield call
    app_module.PRIVACY_SESSION_TOKENS.clear()


def new_audit(app_module, before):
    return [(e["actor"], e["action"], e["detail"]) for e in app_module.get_audit_log()
            if e["id"] > before and e["action"].startswith("privacy.")][::-1]


@pytest.fixture
def audit(app_module):
    before = max([e["id"] for e in app_module.get_audit_log()], default=0)
    return lambda: new_audit(app_module, before)


async def unlock(call, session, **kwargs):
    resp = await call("POST", "/api/privacy/unlock", session, pin=PIN, **kwargs)
    assert resp.status == 200
    return resp, _set_cookie_headers(resp)[0].split(";", 1)[0].split("=", 1)[1]


async def test_every_signed_in_user_can_unlock_and_the_token_stays_out_of_reach(locked, make_user):
    session = make_user("Users")
    assert (await locked("GET", "/api/library", session)).status == 423
    resp, token = await unlock(locked, session)
    attrs = _cookie_attrs(_set_cookie_headers(resp)[0])
    assert attrs["httponly"] is True and attrs["samesite"] == "Strict" and "secure" not in attrs
    assert token and token not in await resp.text() and "token" not in await resp.json()
    assert (await locked("GET", "/api/library", session, token)).status == 200


async def test_cookie_is_secure_over_https(locked, make_user):
    resp, _ = await unlock(locked, make_user("Users"), headers={"X-Forwarded-Proto": "https"})
    assert _cookie_attrs(_set_cookie_headers(resp)[0])["secure"] is True


async def test_lockout_refuses_the_right_pin_and_only_that_user(locked, make_user, clock, audit):
    kim, lee = make_user("Users", username="zzkim"), make_user("Users", username="zzlee")
    for n in range(5):
        resp = await locked("POST", "/api/privacy/unlock", kim, pin="0000")
        assert resp.status == 403
        assert (await resp.json())["retry_after"] == (60 if n == 4 else 0)
    resp = await locked("POST", "/api/privacy/unlock", kim, pin=PIN)
    assert resp.status == 429 and resp.headers["Retry-After"] == "60"
    assert (await resp.json())["error"] == "Too many wrong PINs. Try again in 1 minute."
    status = (await (await locked("GET", "/api/privacy/status", kim)).json())["privacy"]
    assert status["retry_after"] == 60 and status["unlocked"] is False
    await unlock(locked, lee)
    clock.now += 60
    assert (await (await locked("POST", "/api/privacy/unlock", kim, pin="0000")).json())["retry_after"] == 120
    clock.now += 120
    await unlock(locked, kim)
    assert (await (await locked("POST", "/api/privacy/unlock", kim, pin="0000")).json())["retry_after"] == 0
    assert audit() == [("zzkim", "privacy.lockout", "Too many wrong PINs: locked out for 1 minute"),
                       ("zzkim", "privacy.lockout", "Too many wrong PINs: locked out for 2 minutes")]


async def test_settings_page_counts_towards_the_same_limit(locked, make_user, app_module):
    admin = make_user("Admin")
    assert (await locked("POST", "/api/privacy/settings", admin, enabled=False)).status == 403
    for n in range(5):
        path = "/api/privacy/settings" if n % 2 else "/api/privacy/unlock"
        assert (await locked("POST", path, admin, pin="0000", current_pin="0000", enabled=False)).status == 403
    assert (await locked("POST", "/api/privacy/settings", admin, current_pin=PIN, enabled=False)).status == 429
    assert (await locked("POST", "/api/privacy/unlock", admin, pin=PIN)).status == 429
    assert app_module.privacy_is_enabled()


async def test_admin_password_ends_the_wait_but_does_not_unlock(locked, make_user, app_module, audit):
    admin = make_user("Admin", username="zzadmin", password=PASSWORD)
    for _ in range(5):
        await locked("POST", "/api/privacy/unlock", admin, pin="0000")
    assert (await locked("POST", "/api/privacy/clear-lockout", admin, password="zzwrong")).status == 403
    assert (await locked("POST", "/api/privacy/unlock", admin, pin=PIN)).status == 429
    resp = await locked("POST", "/api/privacy/clear-lockout", admin, password=PASSWORD)
    assert resp.status == 200 and not _set_cookie_headers(resp)
    assert (await resp.json())["privacy"]["unlocked"] is False
    assert (await locked("GET", "/api/library", admin)).status == 423
    await unlock(locked, admin)
    assert [entry[1] for entry in audit()] == ["privacy.lockout", "privacy.lockout.clear"]


async def test_wrong_passwords_there_count_as_failed_sign_ins(locked, make_user, client):
    admin = make_user("Admin", username="zzadmin", password=PASSWORD)
    for _ in range(10):
        assert (await locked("POST", "/api/privacy/clear-lockout", admin, password="zzwrong")).status == 403
    assert (await locked("POST", "/api/privacy/clear-lockout", admin, password=PASSWORD)).status == 429
    resp = await client.post("/api/auth/login", json={"username": "zzadmin", "password": PASSWORD})
    assert resp.status == 429


async def test_who_cannot_end_the_wait(locked, make_user, app_module):
    manager = make_user("Manager", username="zzmanager", password=PASSWORD)
    sso = make_user("Admin", username="zzsso", password=PASSWORD)
    app_module.auth_data["users"]["zzsso"].update(auth_backend="oidc", password_hash="", password_salt="")
    for session in (manager, sso):
        status = (await (await locked("GET", "/api/privacy/status", session)).json())["privacy"]
        assert status["can_clear_lockout"] is False
        assert (await locked("POST", "/api/privacy/clear-lockout", session, password=PASSWORD)).status == 403
    assert not app_module.SIGNIN_LIMITER.by_user.entries


async def test_an_unlock_belongs_to_one_user_and_ends_at_sign_out(locked, make_user, app_module):
    kim, lee = make_user("Users", username="zzkim"), make_user("Users", username="zzlee")
    _, token = await unlock(locked, kim)
    assert (await locked("GET", "/api/library", lee, token)).status == 423
    assert (await locked("GET", "/api/library", kim, token)).status == 200
    resp = await locked("POST", "/api/auth/logout", kim, token)
    assert token not in app_module.PRIVACY_SESSION_TOKENS
    assert "max-age=0" in _set_cookie_headers(resp)[0].lower()


async def test_a_new_password_ends_the_users_other_unlocks(locked, make_user, app_module):
    kim, boss = make_user("Users", username="zzkim"), make_user("Admin", username="zzboss")
    elsewhere, _ = app_module.create_auth_session("zzboss")
    _, kims = await unlock(locked, kim)
    _, here = await unlock(locked, boss)
    _, there = await unlock(locked, elsewhere)
    for name, left in [("zzboss", {kims, here}), ("zzkim", {here})]:
        resp = await locked("PUT", f"/api/auth/users/{name}", boss, here, password="zz-new-pass-1")
        assert resp.status == 200
        assert set(app_module.PRIVACY_SESSION_TOKENS) == left


async def test_an_unlock_expires_without_requests(locked, make_user, app_module):
    session = make_user("Users")
    _, token = await unlock(locked, session)
    app_module.PRIVACY_SESSION_TOKENS[token]["expires"] -= 15 * 60
    assert (await locked("GET", "/api/library", session, token)).status == 423


@pytest.mark.parametrize("method,path", [
    ("GET", "/api/auth/admin"), ("POST", "/api/auth/users"), ("PUT", "/api/auth/users/zzadmin"),
    ("GET", "/api/admin/system"), ("GET", "/api/some-future-route"), ("GET", "/files/zz.mp4")])
async def test_nothing_else_works_while_locked(locked, make_user, method, path):
    # Setting a new password here would let someone end PIN lockouts again and again.
    assert (await locked(method, path, make_user("Admin", username="zzadmin"), password="zz-new-pass")).status == 423


async def test_source_names_are_hidden_while_locked(locked, make_user):
    admin = make_user("Admin")
    assert (await (await locked("GET", "/api/auth/status", admin)).json())["source_grants"] == []
    _, token = await unlock(locked, admin)
    assert (await (await locked("GET", "/api/auth/status", admin, token)).json())["source_grants"]


async def test_changing_the_pin(locked, make_user, app_module, audit):
    admin, user = make_user("Admin", username="zzadmin"), make_user("Users")
    _, admin_token = await unlock(locked, admin)
    _, user_token = await unlock(locked, user)
    resp = await locked("POST", "/api/privacy/settings", admin, admin_token, new_pin="123")
    assert resp.status == 400 and (await resp.json())["error"] == "PIN must be at least 4 characters"
    resp = await locked("POST", "/api/privacy/settings", admin, admin_token, new_pin="1470", session_timeout_minutes=5)
    assert resp.status == 200
    text = await resp.text()
    assert "pin_hash" not in text and "pin_salt" not in text
    new_token = _set_cookie_headers(resp)[0].split(";", 1)[0].split("=", 1)[1]
    assert (await locked("GET", "/api/library", admin, new_token)).status == 200
    assert (await locked("GET", "/api/library", user, user_token)).status == 423
    assert (await locked("POST", "/api/privacy/unlock", user, pin=PIN)).status == 403
    assert audit() == [("zzadmin", "privacy.settings", "PIN lock on, locks after 5 min, new PIN")]
    assert (await locked("POST", "/api/privacy/settings", user, new_pin="9999")).status == 403
