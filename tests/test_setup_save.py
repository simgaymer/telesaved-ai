"""First-run setup: saving the settings, and carrying the accounts to the chosen data folder."""

import json
import os

import pytest
from pinned import SETUP_CODE

ADMIN = {"username": "zzadmin", "password": "correct-horse-1", "setup_code": SETUP_CODE}


@pytest.fixture
def new_server(app_module, monkeypatch, tmp_path):
    """No config.json yet; the wizard's config goes to a temporary folder."""
    monkeypatch.setattr(app_module, "CONFIG_MISSING", True)
    monkeypatch.setattr(app_module, "SETUP_SAVED", False)
    monkeypatch.setattr(app_module, "CONFIG_FILE", str(tmp_path / "config.json"))
    return tmp_path


def settings(folder):
    return {"api_id": 1, "api_hash": "synthetic", "base_path": str(folder)}


async def test_only_an_admin_saves_the_settings(client, new_server, make_user, headers):
    resp = await client.post("/api/setup/save", json=settings(new_server / "data"))
    assert resp.status == 401
    manager = make_user("Manager")
    resp = await client.post("/api/setup/save", json=settings(new_server / "data"), headers=headers(manager))
    assert resp.status == 403
    assert os.listdir(new_server) == []


async def test_save_carries_the_account_and_asks_for_a_restart(client, new_server, app_module):
    assert (await (await client.get("/api/health")).json())["setup_required"] is True
    assert (await client.post("/api/auth/bootstrap", json=ADMIN)).status == 200
    resp = await client.post("/api/setup/save", json=settings(new_server / "data"))
    body = await resp.json()
    assert resp.status == 200 and body["existing_accounts"] is False

    assert json.loads((new_server / "config.json").read_text()) == settings(new_server / "data")
    users = json.loads((new_server / "data" / "auth.json").read_text())["users"]
    assert app_module._auth.verify_password(ADMIN["password"], users["zzadmin"])
    for path in ("/api/health", "/api/setup/status"):
        state = await (await client.get(path)).json()
        assert (state["setup_required"], state["restart_required"]) == (False, True)


async def test_accounts_already_in_the_folder_are_kept(client, new_server):
    folder = new_server / "library"
    folder.mkdir()
    before = json.dumps({"users": {"zzold": {"username": "zzold"}}})
    (folder / "auth.json").write_text(before)
    await client.post("/api/auth/bootstrap", json=ADMIN)
    resp = await client.post("/api/setup/save", json=settings(folder))
    assert (await resp.json())["existing_accounts"] is True
    assert (folder / "auth.json").read_text() == before


async def test_keeping_the_current_folder_leaves_its_accounts_alone(client, new_server, app_module):
    await client.post("/api/auth/bootstrap", json=ADMIN)
    before = open(app_module.AUTH_FILE).read()
    resp = await client.post("/api/setup/save", json=settings(app_module.BASE_PATH))
    assert (await resp.json())["existing_accounts"] is False
    assert open(app_module.AUTH_FILE).read() == before


async def test_a_folder_that_cannot_be_created_saves_nothing(client, new_server):
    (new_server / "file").write_text("")
    await client.post("/api/auth/bootstrap", json=ADMIN)
    resp = await client.post("/api/setup/save", json=settings(new_server / "file" / "data"))
    assert resp.status == 400 and "Can't create the folder" in (await resp.json())["error"]
    assert not (new_server / "config.json").exists()
    assert (await (await client.get("/api/health")).json())["setup_required"] is True


def test_first_start_falls_back_when_the_default_folder_is_unusable(app_module, tmp_path):
    usable = str(tmp_path / "new")
    assert app_module.first_run_base_path(usable) == usable and os.path.isdir(usable)
    (tmp_path / "file").write_text("")
    fallback = app_module.first_run_base_path(str(tmp_path / "file" / "x"))
    assert fallback == os.path.join(app_module.APP_DIR, "media")
