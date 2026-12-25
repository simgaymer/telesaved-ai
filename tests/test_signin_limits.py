"""Limits on password guessing (telesaved/signin_limits.py and POST /api/auth/login)."""

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import telesaved.signin_limits as limits

PASSWORD = "synthetic-pass-1"
WRONG = "synthetic-wrong"
PROXIES = limits.parse_trusted_proxies(["127.0.0.1"])[0]


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def limiter(clock):
    return limits.SignInLimiter(clock)


def fail(limiter, times, username="zzkim", address="192.0.2.1"):
    return [entry for _ in range(times) for entry in limiter.record_failure(username, address)]


# ── Limiter ───────────────────────────────────────────────────────────────────

def test_limits_are_the_documented_ones():
    assert (limits.MAX_PER_USER_AND_ADDRESS, limits.MAX_PER_ADDRESS, limits.WINDOW_SECONDS) == (10, 50, 300)


def test_tenth_failure_blocks_that_user_from_that_address_only(limiter):
    fail(limiter, 9)
    assert limiter.retry_after("zzkim", "192.0.2.1") == 0
    fail(limiter, 1)
    assert limiter.retry_after("zzkim", "192.0.2.1") == 300
    assert limiter.retry_after("zzkim", "192.0.2.2") == 0
    assert limiter.retry_after("zzlee", "192.0.2.1") == 0


def test_window_slides(limiter, clock):
    # A window that restarts would allow 9 failures at its end and 10 more right after.
    fail(limiter, 1)
    clock.now += 290
    fail(limiter, 8)
    clock.now += 11  # the first failure has expired, the other 8 haven't
    fail(limiter, 1)
    assert limiter.retry_after("zzkim", "192.0.2.1") == 0
    fail(limiter, 1)
    assert limiter.retry_after("zzkim", "192.0.2.1") == 289


def test_block_ends_when_the_window_passes(limiter, clock):
    fail(limiter, 10)
    clock.now += 299.5
    assert limiter.retry_after("zzkim", "192.0.2.1") == 1
    clock.now += 0.5
    assert limiter.retry_after("zzkim", "192.0.2.1") == 0


def test_success_clears_the_user_but_not_the_address(limiter):
    for n in range(49):
        fail(limiter, 1, username=f"zz{n}")
    limiter.record_success("zz0", "192.0.2.1")
    assert ("zz0", "192.0.2.1") not in limiter.by_user.entries
    assert limiter.retry_after("zzother", "192.0.2.1") == 0
    fail(limiter, 1)
    assert limiter.retry_after("zzother", "192.0.2.1") == 300
    assert limiter.retry_after("zzother", "192.0.2.2") == 0


def test_lockout_is_reported_once_per_window(limiter, clock):
    for _ in range(10):
        started = fail(limiter, 1)
        clock.now += 20
    assert len(started) == 1 and "zzkim" in started[0] and "192.0.2.1" in started[0]
    clock.now += 101  # the oldest failure expired, so one more try is allowed
    assert limiter.retry_after("zzkim", "192.0.2.1") == 0
    assert fail(limiter, 1) == []
    assert limiter.retry_after("zzkim", "192.0.2.1") > 0
    clock.now += 600
    assert len(fail(limiter, 10)) == 1


def test_memory_is_bounded(limiter, monkeypatch):
    monkeypatch.setattr(limits, "MAX_TRACKED", 100)
    for n in range(1000):
        limiter.record_failure(f"zzmade-up{n}", f"198.51.{n // 250}.{n % 250}")
    assert len(limiter.by_user.entries) == len(limiter.by_address.entries) == 100
    assert next(iter(limiter.by_user.entries))[0] == "zzmade-up900"  # oldest went first
    fail(limiter, 500)
    assert len(limiter.by_user.entries["zzkim", "192.0.2.1"].times) == 10
    assert len(limiter.by_address.entries["192.0.2.1"].times) == 50


def test_expired_entries_are_dropped(limiter, clock):
    for n in range(20):
        fail(limiter, 1, username=f"zz{n}", address=f"192.0.2.{n + 10}")
    clock.now += 300
    fail(limiter, 1)
    assert list(limiter.by_user.entries) == [("zzkim", "192.0.2.1")]
    assert list(limiter.by_address.entries) == ["192.0.2.1"]


# ── Client address ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("peer,forwarded,trusted,expected", [
    ("192.0.2.1", [], [], "192.0.2.1"),
    ("127.0.0.1", ["203.0.113.5"], [], "127.0.0.1"),                      # nothing is trusted by default
    ("192.0.2.1", ["203.0.113.5"], ["127.0.0.1"], "192.0.2.1"),            # not from the proxy
    ("127.0.0.1", ["203.0.113.5"], ["127.0.0.1"], "203.0.113.5"),
    ("127.0.0.1", ["198.51.100.9, 203.0.113.5"], ["127.0.0.1"], "203.0.113.5"),    # made up by the client
    ("127.0.0.1", ["198.51.100.9", "203.0.113.5"], ["127.0.0.1"], "203.0.113.5"),  # same, as two headers
    ("127.0.0.1", ["203.0.113.5, 10.0.0.7"], ["127.0.0.1", "10.0.0.0/24"], "203.0.113.5"),
    ("127.0.0.1", ["203.0.113.5, nonsense"], ["127.0.0.1"], "127.0.0.1"),
    ("127.0.0.1", [""], ["127.0.0.1"], "127.0.0.1"),
    ("127.0.0.1", [], ["127.0.0.1"], "127.0.0.1"),
    ("::ffff:192.0.2.1", [], [], "192.0.2.1"),
    ("::ffff:127.0.0.1", ["203.0.113.5"], ["127.0.0.1"], "203.0.113.5"),
    ("2001:db8:1:2:3:4:5:6", [], [], "2001:db8:1:2::/64"),
    ("2001:db8:1:2:ffff::1", [], [], "2001:db8:1:2::/64"),
    ("fe80::1%eth0", [], [], "fe80::/64"),
    (None, ["203.0.113.5"], ["127.0.0.1"], "unknown"),
])
def test_client_address(peer, forwarded, trusted, expected):
    networks, invalid = limits.parse_trusted_proxies(trusted)
    assert invalid == []
    assert limits.client_address(peer, forwarded, networks) == expected


def test_parse_trusted_proxies():
    assert limits.parse_trusted_proxies(None) == ((), [])
    assert [str(n) for n in limits.parse_trusted_proxies("10.0.0.5")[0]] == ["10.0.0.5/32"]
    networks, invalid = limits.parse_trusted_proxies(["10.0.0.5/24", "proxy.example", 5, ""])
    assert [str(n) for n in networks] == ["10.0.0.0/24"]
    assert invalid == ["proxy.example", "5", ""]
    assert limits.parse_trusted_proxies(True) == ((), ["True"])


def test_setting_is_read_from_config_json_at_startup(tmp_path):
    repo = Path(limits.__file__).parent.parent
    shutil.copy(repo / "app.py", tmp_path)
    shutil.copytree(repo / "telesaved", tmp_path / "telesaved", ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / "config.json").write_text(json.dumps({
        "api_id": 0, "api_hash": "", "base_path": str(tmp_path / "library"),
        "trusted_proxies": ["127.0.0.1", "proxy.example"]}))
    code = """
import sys
from unittest.mock import MagicMock
for name in ("clip", "faiss", "torch", "PIL", "PIL.Image", "ultralytics"):
    sys.modules[name] = MagicMock()
sys.modules["clip"].load.return_value = (MagicMock(), MagicMock())
import app
print("trusted:", [str(n) for n in app.TRUSTED_PROXIES])
"""
    result = subprocess.run([sys.executable, "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert "trusted: ['127.0.0.1/32']" in result.stdout
    log = (tmp_path / "library" / "telesaved.log").read_text()
    assert "Ignoring invalid trusted_proxies" in log and "proxy.example" in log


# ── Sign-in route ─────────────────────────────────────────────────────────────

@pytest.fixture
def sign_in(client, app_module, monkeypatch, clock):
    """sign_in(username, password, address): each address arrives through a trusted proxy."""
    monkeypatch.setattr(app_module, "TRUSTED_PROXIES", PROXIES)
    monkeypatch.setattr(app_module.SIGNIN_LIMITER, "clock", clock)
    # The real hash is slow on purpose, and these tests sign in hundreds of times.
    monkeypatch.setattr(app_module._auth, "hash_password", lambda password, salt=None: (
        salt or "zzsalt", hashlib.sha256(f"{salt or 'zzsalt'}{password}".encode()).hexdigest()))

    async def _sign_in(username, password=WRONG, address="192.0.2.1"):
        client.session.cookie_jar.clear()
        return await client.post("/api/auth/login", json={"username": username, "password": password},
                                 headers={"X-Forwarded-For": address})

    return _sign_in


def lockouts(app_module):
    return [e["detail"] for e in app_module.get_audit_log() if e["action"] == "login.lockout"]


async def test_user_is_blocked_from_one_address(sign_in, make_user, app_module, clock):
    make_user("Users", username="zzkim", password=PASSWORD)
    before = len(lockouts(app_module))
    for n in range(10):
        assert (await sign_in("zzkim")).status == 401, n
    resp = await sign_in("zzkim", PASSWORD)
    assert resp.status == 429
    assert resp.headers["Retry-After"] == "300"
    assert (await resp.json())["error"] == "Too many failed sign-ins. Try again in 5 minutes."
    assert (await sign_in("zzkim", PASSWORD, "192.0.2.2")).status == 200
    entries = lockouts(app_module)[:len(lockouts(app_module)) - before]
    assert entries == ["Sign-in as zzkim from 192.0.2.1 blocked: 10 failures in 5 minutes"]
    clock.now += 300
    assert (await sign_in("zzkim", PASSWORD)).status == 200


async def test_address_is_blocked_after_failing_across_usernames(sign_in, make_user, client, headers, app_module):
    session = make_user("Users", username="zzkim", password=PASSWORD)
    before = len(lockouts(app_module))
    for n in range(50):
        assert (await sign_in(f"zzmade-up{n}")).status == 401, n
    resp = await sign_in("zzkim", PASSWORD)
    assert resp.status == 429 and int(resp.headers["Retry-After"]) > 0
    assert (await sign_in("zzkim", PASSWORD, "192.0.2.2")).status == 200
    already_in = await client.get("/api/library", headers={**headers(session), "X-Forwarded-For": "192.0.2.1"})
    assert already_in.status == 200
    entries = lockouts(app_module)[:len(lockouts(app_module)) - before]
    assert entries == ["All password sign-ins from 192.0.2.1 blocked: 50 failures in 5 minutes"]


async def test_friends_sharing_an_address_are_blocked_one_by_one(sign_in, make_user):
    make_user("Users", username="zzkim", password=PASSWORD)
    make_user("Users", username="zzlee", password=PASSWORD)
    for _ in range(10):
        await sign_in("zzkim")
    assert (await sign_in("zzkim", PASSWORD)).status == 429
    assert (await sign_in("zzlee", PASSWORD)).status == 200


async def test_forwarded_header_is_ignored_by_default(client, make_user, app_module):
    assert app_module.TRUSTED_PROXIES == ()
    make_user("Users", username="zzkim", password=PASSWORD)
    statuses = []
    for n in range(11):
        resp = await client.post("/api/auth/login", json={"username": "zzkim", "password": WRONG},
                                 headers={"X-Forwarded-For": f"203.0.113.{n}"})
        statuses.append(resp.status)
    assert statuses == [401] * 10 + [429]


async def test_answer_does_not_reveal_whether_the_username_exists(sign_in, make_user, app_module, monkeypatch):
    make_user("Users", username="zzkim", password=PASSWORD)
    make_user("Users", username="zzoff", password=PASSWORD, disabled=True)
    make_user("Users", username="zzldap", password=PASSWORD)
    app_module.auth_data["users"]["zzldap"].update(auth_backend="ldap", password_hash="", password_salt="")
    hashed = []
    real = app_module._auth.hash_password
    monkeypatch.setattr(app_module._auth, "hash_password", lambda *a, **k: hashed.append(1) or real(*a, **k))
    answers = {}
    for username in ("zzkim", "zzoff", "zzldap", "zznobody"):
        hashed.clear()
        seen = []
        for _ in range(11):
            resp = await sign_in(username, address=f"192.0.2.{len(answers) + 10}")
            seen.append((resp.status, await resp.text(), resp.headers.get("Retry-After")))
        answers[username] = (seen, len(hashed))  # hashing dominates the response time
    assert answers["zzkim"][1] == 10
    assert all(answer == answers["zzkim"] for answer in answers.values())


async def test_disabled_user_with_the_right_password_is_refused(sign_in, make_user):
    make_user("Users", username="zzoff", password=PASSWORD, disabled=True)
    assert (await sign_in("zzoff", PASSWORD)).status == 401


@pytest.mark.parametrize("body", ["[]", "null", "not json", '{"username": "!!!", "password": "x"}'])
async def test_malformed_sign_ins_are_refused_and_counted(client, app_module, body):
    resp = await client.post("/api/auth/login", data=body, headers={"Content-Type": "application/json"})
    assert resp.status == 401
    assert len(app_module.SIGNIN_LIMITER.by_address.entries["127.0.0.1"].times) == 1


async def test_setup_page_keeps_trusted_proxies(client, make_user, headers, app_module, monkeypatch, tmp_path):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"api_id": 1, "api_hash": "old", "base_path": "old", "trusted_proxies": ["127.0.0.1"]}))
    monkeypatch.setattr(app_module, "CONFIG_FILE", str(config))
    monkeypatch.setattr(app_module, "SETUP_SAVED", False)
    base = tmp_path / "library"
    resp = await client.post("/api/setup/save", headers=headers(make_user("Admin")),
                             json={"api_id": 2, "api_hash": "synthetic", "base_path": str(base)})
    assert resp.status == 200, await resp.text()
    assert json.loads(config.read_text()) == {
        "api_id": 2, "api_hash": "synthetic", "base_path": str(base), "trusted_proxies": ["127.0.0.1"]}
