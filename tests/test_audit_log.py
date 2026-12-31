"""Sign-in settings are in the audit log. Backups are complete, and restoring one keeps the audit log.

Synthetic data only."""

import json
import os
import shutil
import sqlite3
import zipfile

import pytest

SECRET = "zz-Synthetic-secret-1"


@pytest.fixture
def entries(app_module):
    """The audit log since the test began, oldest first."""
    before = len(app_module.get_audit_log(limit=1000))
    return lambda: [(e["actor"], e["action"], e["detail"]) for e in app_module.get_audit_log(limit=1000)[::-1]][before:]


@pytest.fixture
def send(client, make_user, headers):
    admin = headers(make_user("Admin", username="zzadmin"))

    async def _send(method, path, body=None, status=200):
        resp = await client.request(method, path, json=body, headers=admin)
        assert resp.status == status, await resp.text()
        return await resp.json()
    return _send


# ── Sign-in settings ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("path,first,second,details", [
    ("/api/auth/ldap/settings",
     {"enabled": True, "server_uri": "ldaps://ldap.example.test", "bind_password": SECRET},
     {"enabled": False, "group_mappings": {"zz": ["Admin"]}},
     ["LDAP on, server ldaps://ldap.example.test; changed: bind_password, enabled, server_uri",
      "LDAP off, server ldaps://ldap.example.test; changed: enabled, group_mappings"]),
    ("/api/auth/oidc/settings",
     {"settings": {"enabled": True, "issuer": "https://sso.example.test", "client_secret": SECRET,
                   "public_base_url": "https://telesaved.example.test"}},
     {"settings": {"default_groups": ["Manager"]}},
     ["Single sign-on on, server https://sso.example.test; changed: client_secret, enabled, issuer, public_base_url",
      "Single sign-on on, server https://sso.example.test; changed: default_groups"]),
])
async def test_sign_in_settings_are_logged_without_secrets(send, entries, app_module, path, first, second, details):
    app_module.oidc_validate_settings(app_module.oidc_settings_current())  # fills in what a first save would
    for body in (first, first, second):  # saving the same again changes nothing, so it isn't logged
        await send("PUT", path, body)
    action = path.split("/")[3] + ".settings"
    assert entries() == [("zzadmin", action, detail) for detail in details]
    assert SECRET not in json.dumps(app_module.get_audit_log(limit=1000))


async def test_refused_sign_in_settings_are_not_logged(send, entries):
    await send("PUT", "/api/auth/oidc/settings", {"public_base_url": "zz"}, status=400)
    assert entries() == []


async def test_a_long_server_address_does_not_hide_what_changed(send, entries):
    await send("PUT", "/api/auth/ldap/settings", {"server_uri": "ldaps://" + "z" * 900, "bind_dn": "zz"})
    assert entries()[0][2].endswith("changed: bind_dn, server_uri")


async def test_syncing_an_ldap_user_is_logged(send, entries, app_module, monkeypatch):
    class Entry(dict):
        entry_dn = "uid=zzkim"

    class Connection:
        def unbind(self):
            pass
    monkeypatch.setattr(app_module, "ldap_service_connection", lambda settings: Connection())
    monkeypatch.setattr(app_module, "ldap_find_user_entry", lambda *args: Entry())
    monkeypatch.setattr(app_module, "ldap_group_names_for_user", lambda *args: ([], []))
    await send("POST", "/api/auth/ldap/sync-user", {"username": "zzkim"})
    assert entries() == [("zzadmin", "user.sync", "Synced user zzkim from LDAP")]


# ── Restoring a backup ────────────────────────────────────────────────────────

@pytest.fixture
def backups(app_module, monkeypatch):
    monkeypatch.setattr(app_module, "build_faiss_index", lambda: (None, []))
    monkeypatch.setattr(app_module, "_persist_faiss_index", lambda *args: None)
    yield app_module.BACKUP_PATH
    assert [name for name in os.listdir(app_module.BACKUP_PATH) if name.endswith("-tmp")] == []
    for name in os.listdir(app_module.BASE_PATH):
        assert not name.endswith(".restore-tmp"), name
        if ".pre-restore-" in name:
            os.remove(os.path.join(app_module.BASE_PATH, name))
    shutil.rmtree(app_module.BACKUP_PATH)


def change_database(backups, filename, change):
    """The same backup with another database; change() gets the path of the database."""
    path, db = os.path.join(backups, filename), os.path.join(backups, "zz.db")
    with zipfile.ZipFile(path) as src:
        files = {name: src.read(name) for name in src.namelist()}
    with open(db, "wb") as f:
        f.write(files["telesaved.db"])
    change(db)
    with open(db, "rb") as f:
        files["telesaved.db"] = f.read()
    with zipfile.ZipFile(path, "w") as dst:
        for name, data in files.items():
            dst.writestr(name, data)


def in_database(sql):
    def change(path):
        conn = sqlite3.connect(path)
        with conn:
            conn.executescript(sql)
        conn.close()
    return change


async def test_backups_have_the_newest_changes(send, app_module, backups):
    """Also the copies made right before a restore, which are the way back from it."""
    def last_entry(path):
        conn = sqlite3.connect(path)
        try:
            return conn.execute("SELECT action FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()[0]
        finally:
            conn.close()

    def last_entry_in_zip(filename):
        with zipfile.ZipFile(os.path.join(backups, filename)) as zf:
            zf.extract("telesaved.db", os.path.join(backups, "zz"))
        return last_entry(os.path.join(backups, "zz", "telesaved.db"))

    app_module.append_audit_log("zzadmin", "zz.newest")
    filename = (await send("POST", "/api/admin/backups"))["backup"]["filename"]
    assert last_entry_in_zip(filename) == "zz.newest"
    app_module.append_audit_log("zzadmin", "zz.newer")
    result = (await send("POST", "/api/admin/backups/restore", {"filename": filename}))["result"]
    assert last_entry_in_zip(result["safety_backup"]["filename"]) == "zz.newer"
    copies = [name for name in os.listdir(app_module.BASE_PATH) if ".pre-restore-" in name]
    assert [last_entry(os.path.join(app_module.BASE_PATH, name)) for name in copies] == ["zz.newer"]


async def test_restoring_a_backup_keeps_the_audit_log(send, entries, app_module, backups):
    """Restored twice: what the backup already holds must not appear again."""
    app_module.tags["zz-kept.mp4"] = ["zz"]
    try:
        app_module.append_audit_log("zzadmin", "zz.before", "in the backup too")
        filename = (await send("POST", "/api/admin/backups"))["backup"]["filename"]
        app_module.append_audit_log("zzadmin", "zz.after", "same")
        app_module.append_audit_log("zzadmin", "zz.after", "same")
        for _ in range(2):
            del app_module.tags["zz-kept.mp4"]
            app_module.save_state()
            await send("POST", "/api/admin/backups/restore", {"filename": filename})
            assert app_module.tags["zz-kept.mp4"] == ["zz"]  # the database itself did come back
            assert app_module.load_state_from_sqlite({})["tags"]["zz-kept.mp4"] == ["zz"]
        assert [entry[1] for entry in entries()] == [
            "zz.before", "backup.create", "zz.after", "zz.after", "backup.restore", "backup.restore"]
        assert entries()[-1] == ("zzadmin", "backup.restore", f"Restored backup {filename}")
    finally:
        app_module.tags.pop("zz-kept.mp4", None)
        app_module.save_state()


async def test_entries_only_the_backup_has_are_added_in_order(send, entries, app_module, backups):
    """As when a backup is restored on a new server."""
    filename = (await send("POST", "/api/admin/backups"))["backup"]["filename"]
    change_database(backups, filename, in_database(
        "INSERT INTO audit_log (actor, action, detail, created_at) VALUES ('zzold', 'zz.old', '', '2001-01-01T00:00:00')"))
    await send("POST", "/api/admin/backups/restore", {"filename": filename})
    log = app_module.get_audit_log(limit=1000)
    assert log[-1]["action"] == "zz.old" and log[0]["action"] == "backup.restore"
    assert [e["action"] for e in log].count("zz.old") == 1
    assert "backup.create" in [e["action"] for e in log]
    with app_module.sqlite_connect() as conn:
        conn.execute("DELETE FROM audit_log WHERE action = 'zz.old'")


async def test_a_backup_from_before_the_audit_log_keeps_it_too(send, entries, backups):
    filename = (await send("POST", "/api/admin/backups"))["backup"]["filename"]
    change_database(backups, filename, in_database("DROP TABLE audit_log"))
    await send("POST", "/api/admin/backups/restore", {"filename": filename})
    assert [entry[1] for entry in entries()] == ["backup.create", "backup.restore"]


async def test_a_damaged_backup_changes_nothing(send, entries, app_module, backups):
    def damage(path):
        with open(path, "wb") as f:
            f.write(b"zz not a database " * 500)
    filename = (await send("POST", "/api/admin/backups"))["backup"]["filename"]
    change_database(backups, filename, damage)
    app_module.append_audit_log("zzadmin", "zz.after")
    await send("POST", "/api/admin/backups/restore", {"filename": filename}, status=500)
    assert [entry[1] for entry in entries()] == ["backup.create", "zz.after"]
