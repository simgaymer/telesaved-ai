"""Password changes: your own through POST /api/auth/password, another user's as an administrator.

Synthetic data only."""

import json

import pytest

OLD = "synthetic-pass-1"
NEW = "synthetic-pass-2"
OWN = "/api/auth/password"


@pytest.fixture
def audit(app_module):
    before = max([e["id"] for e in app_module.get_audit_log()], default=0)
    return lambda: [(e["actor"], e["action"], e["detail"]) for e in app_module.get_audit_log() if e["id"] > before][::-1]


@pytest.fixture
def change(client, headers):
    async def _change(session, current=OLD, new=NEW):
        return await client.post(OWN, headers=headers(session), json={"current_password": current, "new_password": new})
    return _change


async def sign_in(client, username, password):
    client.session.cookie_jar.clear()
    resp = await client.post("/api/auth/login", json={"username": username, "password": password})
    client.session.cookie_jar.clear()
    return resp.status


async def test_every_local_user_can_change_their_own_password(client, make_user, headers, app_module, change, audit):
    here = make_user("Users", username="zzkim", password=OLD)
    elsewhere, _ = app_module.create_auth_session("zzkim")
    lee = make_user("Users", username="zzlee", password=OLD)
    assert (await change(here)).status == 200
    assert (await client.get("/api/library", headers=headers(here))).status == 200
    assert (await client.get("/api/library", headers=headers(elsewhere))).status == 401
    assert (await client.get("/api/library", headers=headers(lee))).status == 200
    assert await sign_in(client, "zzkim", OLD) == 401
    assert await sign_in(client, "zzkim", NEW) == 200
    assert await sign_in(client, "zzlee", OLD) == 200
    assert audit() == [("zzkim", "user.password", "Changed their own password")]


@pytest.mark.parametrize("current,new,status", [
    ("zz-wrong-pass", NEW, 403), ("", NEW, 403), (None, NEW, 403), ([OLD], NEW, 403),
    (OLD, "short", 400), (OLD, "", 400), (OLD, None, 400), (OLD, ["x"] * 9, 400),
])
async def test_a_refused_change_changes_nothing(client, make_user, app_module, change, audit, current, new, status):
    here = make_user("Users", username="zzkim", password=OLD)
    elsewhere, _ = app_module.create_auth_session("zzkim")
    assert (await change(here, current, new)).status == status
    assert {here, elsewhere} <= set(app_module.AUTH_SESSIONS)
    assert audit() == []
    assert await sign_in(client, "zzkim", OLD) == 200


async def test_it_needs_a_session(client, make_user, change):
    make_user("Users", username="zzkim", password=OLD)
    assert (await change("zz-no-session")).status == 401


async def test_wrong_current_passwords_count_as_failed_sign_ins(client, make_user, change, audit):
    session = make_user("Users", username="zzkim", password=OLD)
    for _ in range(10):
        assert (await change(session, "zz-wrong-pass")).status == 403
    resp = await change(session)
    assert resp.status == 429 and int(resp.headers["Retry-After"]) > 0
    assert await sign_in(client, "zzkim", OLD) == 429
    assert [entry[1] for entry in audit()] == ["login.lockout"]


async def test_failed_sign_ins_count_here_too(client, make_user, change):
    session = make_user("Users", username="zzkim", password=OLD)
    for _ in range(10):
        assert await sign_in(client, "zzkim", "zz-wrong-pass") == 401
    assert (await change(session)).status == 429


async def test_it_is_closed_while_the_pin_is_locked(client, make_user, app_module, monkeypatch, change):
    session = make_user("Admin", username="zzadmin", password=OLD)
    salt, digest = app_module.privacy_hash_pin("2580")
    monkeypatch.setitem(app_module.settings_data, "privacy", {"enabled": True, "pin_salt": salt, "pin_hash": digest})
    for current in (OLD, "zz-wrong-pass"):
        assert (await change(session, current)).status == 423
    assert not app_module.SIGNIN_LIMITER.by_user.entries
    assert app_module.verify_password(OLD, app_module.auth_data["users"]["zzadmin"])


@pytest.mark.parametrize("backend", ["ldap", "oidc"])
async def test_passwords_kept_elsewhere_cannot_be_set(client, make_user, headers, app_module, change, audit, backend):
    admin, user = make_user("Admin", username="zzboss"), make_user("Users", username="zzelse", password=OLD)
    record = app_module.auth_data["users"]["zzelse"]
    record.update(auth_backend=backend, password_hash="", password_salt="")
    resp = await client.put("/api/auth/users/zzelse", headers=headers(admin), json={"password": NEW, "display_name": "Zz"})
    assert resp.status == 400
    assert (await change(user)).status == 403
    assert record["password_hash"] == "" and record["display_name"] == "zzelse"
    assert user in app_module.AUTH_SESSIONS and audit() == []
    assert not app_module.SIGNIN_LIMITER.by_user.entries


async def test_an_administrator_sets_a_password(client, make_user, headers, app_module, audit):
    admin, kim = make_user("Admin", username="zzboss"), make_user("Users", username="zzkim", password=OLD)
    # Refused as a whole: the account must not end up disabled with its sessions still open.
    resp = await client.put("/api/auth/users/zzkim", headers=headers(admin), json={"password": "short", "disabled": True})
    assert resp.status == 400
    assert app_module.auth_data["users"]["zzkim"]["disabled"] is False and audit() == []
    resp = await client.put("/api/auth/users/zzkim", headers=headers(admin), json={"password": NEW})
    assert resp.status == 200
    assert kim not in app_module.AUTH_SESSIONS
    assert audit() == [("zzboss", "user.update", "Updated user zzkim, new password")]
    assert await sign_in(client, "zzkim", NEW) == 200


async def test_a_password_change_is_logged_without_the_password(client, make_user, headers, app_module, change, audit):
    admin, kim = make_user("Admin", username="zzboss"), make_user("Users", username="zzkim", password=OLD)
    assert (await change(kim, "zz-wrong-pass")).status == 403
    assert (await change(kim)).status == 200
    resp = await client.put("/api/auth/users/zzkim", headers=headers(admin), json={"password": NEW + "x"})
    assert resp.status == 200
    assert [entry[:2] for entry in audit()] == [("zzkim", "user.password"), ("zzboss", "user.update")]
    log = json.dumps(app_module.get_audit_log())
    assert not any(password in log for password in (OLD, NEW, "zz-wrong-pass"))
