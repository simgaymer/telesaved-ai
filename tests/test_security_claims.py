"""Security claims from CHANGELOG.md that no other test covered, and a check on the list of them.

docs/SECURITY_TESTS.md names the test behind every claim. Synthetic data only."""

import ast
import json
import os
import re
import time
import zipfile

import pytest
from test_deb_builder import REPO, _builder, _heredoc
from test_migration import schema, source  # noqa: F401 (fixtures)
from test_migration_merge import QUIET
from test_privacy_pin import clock, locked, unlock  # noqa: F401 (clock and locked are fixtures)

from telesaved import migration as mig

CLAIMS = os.path.join(REPO, "docs", "SECURITY_TESTS.md")
PASSWORD = "zz-Synthetic-pass-1"


def _read(*path):
    with open(os.path.join(REPO, *path), encoding="utf-8") as f:
        return f.read()


# ── The list itself ───────────────────────────────────────────────────────────

def test_every_listed_test_exists():
    rows = [line for line in _read("docs", "SECURITY_TESTS.md").splitlines()
            if line.startswith("| ") and not line.startswith(("| Claim", "| ---"))]
    assert len(rows) > 40
    functions = {}
    for row in rows:
        named = re.findall(r"`(test_\w+)\.(test_\w+)`", row)
        assert named, f"No test named for: {row}"
        for module, test in named:
            if module not in functions:
                functions[module] = {n.name for n in ast.walk(ast.parse(_read("tests", f"{module}.py")))
                                     if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
            assert test in functions[module], f"{module}.{test} is gone. Without it, nothing checks: {row}"


# ── Tokens ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["privacy_token", "telesaved_privacy_token", "token", "X-Telesaved-Privacy-Token"])
async def test_the_unlock_token_is_not_accepted_in_an_address(locked, make_user, name):  # noqa: F811
    session = make_user("Users")
    _, token = await unlock(locked, session)
    assert (await locked("GET", "/api/library", session, unlock=token)).status == 200
    assert (await locked("GET", f"/api/library?{name}={token}", session)).status == 423


@pytest.mark.parametrize("name", ["telesaved_auth_token", "auth_token", "token", "X-Telesaved-Auth-Token"])
async def test_the_sign_in_token_is_not_accepted_in_an_address(client, make_user, name):
    assert (await client.get(f"/api/library?{name}={make_user('Admin')}")).status == 401


def test_expired_unlocks_are_dropped(app_module, monkeypatch):
    old = {f"zz{n}": {"user_id": "zz", "expires": time.time() - 1} for n in range(501)}
    monkeypatch.setattr(app_module, "PRIVACY_SESSION_TOKENS", old)
    token = app_module.create_privacy_session("zz")
    assert list(old) == [token]


async def test_a_blocked_address_keeps_people_signed_in(client, make_user, headers, app_module):
    session = headers(make_user("Users"))
    for n in range(50):
        app_module.SIGNIN_LIMITER.record_failure(f"zz{n}", "127.0.0.1")
    login = await client.post("/api/auth/login", json={"username": "users1", "password": "correct-horse-1"})
    assert login.status == 429
    assert (await client.get("/api/library", headers=session)).status == 200


# ── LDAP ──────────────────────────────────────────────────────────────────────

class FakeLdap3:
    """A directory with one user. Records what TeleSaved asks and in which order."""

    NONE, SUBTREE, ALL_ATTRIBUTES = "NONE", "SUBTREE", "*"
    USER_DN = "uid=zzldap,dc=example,dc=test"

    def __init__(self):
        self.log = log = []

        class Entry(dict):
            entry_dn = FakeLdap3.USER_DN

        class Connection:
            result = "synthetic"

            def __init__(self, server, user=None, password=None, **kwargs):
                self.user, self.password, self.entries = user, password, []

            def open(self):
                log.append("open")  # returns nothing, like the real one

            def start_tls(self):
                log.append("start_tls")
                return True

            def bind(self):
                log.append(("bind", self.user))
                # Like many real servers, accept a user name without a password as an anonymous sign-in.
                return self.user != FakeLdap3.USER_DN or self.password in (PASSWORD, None)

            def search(self, base, search_filter, **kwargs):
                log.append(("search", search_filter))
                found = "(uid=zzldap)" in search_filter or "(mail=zz@example.test)" in search_filter
                self.entries = [Entry()] if found else []
                return bool(self.entries)

            def unbind(self):
                pass

        self.Connection = Connection

    def Server(self, uri, **kwargs):
        return uri

    def Tls(self, **kwargs):
        return kwargs  # test_ldap_tls.py checks these with the real ldap3


@pytest.fixture
def ldap(app_module, client, make_user, monkeypatch):
    make_user("Admin")  # so that the first account exists
    directory = FakeLdap3()
    monkeypatch.setattr(app_module, "ldap3", directory)
    # What ldap3's own function does; app.py has only a stand-in for it when ldap3 isn't installed.
    monkeypatch.setattr(app_module, "ldap_escape_filter_chars",
                        lambda text: re.sub(r"[\\*()\x00]", lambda m: f"\\{ord(m.group()):02x}", text))
    app_module.ldap_settings_current().update(
        enabled=True, server_uri="ldap://example.test", user_search_base="dc=example,dc=test",
        bind_dn="cn=service", bind_password="zz-service", start_tls=True)

    async def sign_in(username, password):
        resp = await client.post("/api/auth/login", json={"username": username, "password": password})
        client.session.cookie_jar.clear()  # the sign-in cookie would win over headers()
        return resp.status
    directory.sign_in = sign_in
    return directory


async def test_ldap_sign_in_checks_the_users_own_password(ldap, app_module):
    assert await ldap.sign_in("zzldap", PASSWORD) == 200
    assert ("bind", ldap.USER_DN) in ldap.log
    user = app_module.auth_data["users"]["zzldap"]
    assert user["groups"] == ["Users"] and "password_hash" not in user


@pytest.mark.parametrize("username,password", [
    ("zzldap", "wrong"),
    ("zzldap", ""),  # an LDAP server may accept a user name without a password
    ("zzother", PASSWORD),
    ("*", PASSWORD),
])
async def test_ldap_sign_in_is_refused(ldap, app_module, username, password):
    assert await ldap.sign_in(username, password) == 401
    assert "zzldap" not in app_module.auth_data["users"]


def test_ldap_filters_escape_what_the_user_typed(ldap, app_module):
    typed = "zz*)(uid=*"
    settings = app_module.ldap_settings_current()
    assert app_module.ldap_user_search_filter(settings, typed) == r"(uid=zz\2a\29\28uid=\2a)"
    assert "*" not in app_module.ldap_group_search_filter(settings, typed, typed)


async def test_ldap_starts_tls_before_any_password(ldap):
    assert await ldap.sign_in("zzldap", PASSWORD) == 200
    binds = [n for n, step in enumerate(ldap.log) if step[0] == "bind"]
    assert len(binds) == 2
    assert all(ldap.log[n - 2:n] == ["open", "start_tls"] for n in binds)


async def test_ldap_does_not_take_over_a_local_account(ldap, make_user, app_module):
    make_user("Admin", username="zzldap", password="zz-Local-pass-2")
    assert await ldap.sign_in("zzldap", PASSWORD) == 401
    assert app_module.auth_data["users"]["zzldap"]["groups"] == ["Admin"]


@pytest.mark.parametrize("typed", ["zzldap", "ZZldap", "zz@example.test"])
async def test_a_disabled_ldap_user_cannot_sign_in(ldap, app_module, typed):
    # Some servers let people sign in with their email address too.
    app_module.ldap_settings_current()["user_filter"] = "(|(uid={username})(mail={username}))"
    assert await ldap.sign_in("zzldap", PASSWORD) == 200
    users = app_module.auth_data["users"]
    users["zzldap"].update(disabled=True, groups=["Manager"])
    before = json.dumps(users, sort_keys=True)
    assert await ldap.sign_in(typed, PASSWORD) == 401
    assert json.dumps(users, sort_keys=True) == before  # still disabled, not synced, and no second account


async def test_an_ldap_user_can_sign_in_again_once_enabled(ldap, app_module, client, make_user, headers):
    admin = headers(make_user("Admin", username="zzadmin"))
    assert await ldap.sign_in("zzldap", PASSWORD) == 200
    for disabled, status in [(True, 401), (False, 200)]:
        resp = await client.put("/api/auth/users/zzldap", json={"disabled": disabled}, headers=admin)
        assert resp.status == 200
        assert await ldap.sign_in("zzldap", PASSWORD) == status


async def test_syncing_a_disabled_ldap_user_keeps_them_disabled(ldap, app_module, client, make_user, headers):
    assert await ldap.sign_in("zzldap", PASSWORD) == 200
    user = app_module.auth_data["users"]["zzldap"]
    user.update(disabled=True, groups=["Manager"])
    resp = await client.post("/api/auth/ldap/sync-user", json={"username": "zzldap"},
                             headers=headers(make_user("Admin", username="zzadmin")))
    assert resp.status == 200 and (await resp.json())["user"]["disabled"] is True
    assert user["disabled"] is True and user["groups"] == ["Users"]  # the rest is synced
    assert await ldap.sign_in("zzldap", PASSWORD) == 401


async def test_ldap_bind_password_is_never_returned(ldap, client, make_user, headers):
    resp = await client.get("/api/auth/ldap/settings", headers=headers(make_user("Admin")))
    text = await resp.text()
    assert resp.status == 200 and "zz-service" not in text
    assert json.loads(text)["settings"]["bind_password_set"] is True


# ── Audit log ─────────────────────────────────────────────────────────────────

async def test_admin_actions_are_in_the_audit_log(client, make_user, headers, app_module, monkeypatch):
    async def no_reprocess():
        pass
    monkeypatch.setattr(app_module, "reprocess_all_files_job", no_reprocess)
    monkeypatch.setattr(app_module, "restore_metadata_backup", lambda path: {"restored": True})
    admin = headers(make_user("Admin", username="zzauditor"))
    folder = app_module.get_download_directory()
    before = max([e["id"] for e in app_module.get_audit_log()], default=0)
    for method, path, body, action in [
        ("POST", "/api/auth/users", {"username": "zznew", "password": PASSWORD}, "user.create"),
        ("PUT", "/api/auth/users/zznew", {"password": PASSWORD + "2"}, "user.update"),
        ("POST", "/api/auth/source-access",
         {"target_type": "user", "target": "zznew", "source_refs": ["me"]}, "source_acl.update"),
        ("DELETE", "/api/auth/users/zznew", None, "user.delete"),
        ("POST", "/api/auth/groups", {"name": "Zzgroup"}, "group.create"),
        ("PUT", "/api/auth/groups/Zzgroup", {"description": "zz"}, "group.update"),
        ("DELETE", "/api/auth/groups/Zzgroup", None, "group.delete"),
        ("PUT", "/api/auth/ldap/settings", {"bind_dn": "cn=zz", "bind_password": PASSWORD}, "ldap.settings"),
        ("PUT", "/api/auth/oidc/settings", {"client_id": "zz", "client_secret": PASSWORD}, "oidc.settings"),
        ("POST", "/api/admin/system", {"auto_refresh": "10", "download_directory": folder}, "system.settings"),
        ("POST", "/api/admin/scoring", {"weights": {}}, "scoring.update"),
        ("POST", "/api/admin/scoring/reset", None, "scoring.reset"),
        ("POST", "/api/admin/reprocess-all", None, "library.reprocess"),
        ("POST", "/api/tags", {"tag": "Zz Audit Tag"}, "tag.create"),
        ("DELETE", "/api/tags/Zz%20Audit%20Tag", None, "tag.delete"),
        ("POST", "/api/admin/backups", {"label": "zz-audit"}, "backup.create"),
        ("POST", "/api/admin/backups/restore", {"filename": "zz.zip"}, "backup.restore"),
    ]:
        resp = await client.request(method, path, json=body, headers=admin)
        assert resp.status == 200, (action, await resp.text())
        newest = app_module.get_audit_log(limit=1)[0]
        assert newest["id"] > before and (newest["actor"], newest["action"]) == ("zzauditor", action)
        before = newest["id"]
    assert PASSWORD not in json.dumps(app_module.get_audit_log())
    entries = (await (await client.get("/api/admin/audit-log?limit=3", headers=admin)).json())["entries"]
    assert [e["action"] for e in entries] == ["backup.restore", "backup.create", "tag.delete"]


# ── Files ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["..%2Fzz-outside.zip", "..%5Czz-outside.zip", "%2E%2E%2Fzz-outside.zip",
                                  "..%2Fauth.json", "zz.db"])
async def test_backup_downloads_stay_in_the_backup_folder(client, make_user, headers, app_module, name):
    outside = os.path.join(app_module.BASE_PATH, "zz-outside.zip")
    with open(outside, "w") as f:
        f.write("zz-planted")
    try:
        resp = await client.get(f"/api/admin/backups/{name}", headers=headers(make_user("Admin")))
        assert resp.status in (400, 403, 404)
        assert "zz-planted" not in await resp.text()
    finally:
        os.remove(outside)


@pytest.mark.parametrize("name", ["../telesaved.db", "/etc/zz", "auth.json"])
def test_a_backup_with_other_files_is_refused(app_module, tmp_path, name):
    path = tmp_path / "zz.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("manifest.json", "{}")
        zf.writestr(name, "zz")
    with pytest.raises(ValueError):
        app_module.validate_backup_zip(path)


def test_a_bundle_has_no_telegram_login_unless_asked(source, tmp_path):  # noqa: F811
    with open(source.session_file, "wb") as f:
        f.write(b"zz-session-key")
    with open(source.config_file) as f:
        config = json.load(f)
    with open(source.config_file, "w") as f:
        json.dump({**config, "api_hash": "zz-api-hash"}, f)
    bundle = tmp_path / "bundle"
    mig.export_bundle(source, str(bundle), **QUIET)
    for folder, _, files in os.walk(bundle):
        for name in files:
            with open(os.path.join(folder, name), "rb") as f:
                data = f.read()
            assert b"zz-session-key" not in data and b"zz-api-hash" not in data, name


# ── Package and release ───────────────────────────────────────────────────────

def test_the_service_does_not_run_as_root():
    service = _heredoc(_builder(), "SERVICE")
    assert re.search(r"^User=telesaved$", service, re.M) and re.search(r"^Group=telesaved$", service, re.M)
    assert "useradd --system --no-create-home --shell /usr/sbin/nologin telesaved" in _heredoc(_builder(), "POSTINST_BODY")


def test_a_release_is_built_from_a_matching_tag_with_a_checksum():
    steps = _read(".github", "workflows", "release-package.yml")
    order = ['[[ "$TAG" =~ ^v[0-9]+\\.[0-9]+\\.[0-9]+$ ]] || {', "ref: refs/tags/${{ env.TAG }}",
             '[ "v$app_version" = "$TAG" ] || {', "build-telesaved-deb.sh", 'sha256sum "$deb" > "$deb.sha256"',
             'gh release upload "$TAG" "$deb" "$deb.sha256"']
    places = [steps.find(text) for text in order]
    assert -1 not in places and places == sorted(places)
    assert steps.count(">&2; exit 1; }") >= 3
