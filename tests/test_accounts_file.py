"""auth.json: a file that can't be read must never look like a new server without accounts.

The first visitor of a new server creates its administrator. Synthetic data only."""

import json
import os

import pytest
from test_listen import start_service  # noqa: F401 (a fixture)
from test_setup_save import ADMIN, new_server, settings  # noqa: F401 (new_server is a fixture)

import telesaved.auth as auth

DAMAGED = {
    "cut off": b'{"users": {"zzadmin": {"user',
    "empty": b"",
    "zeros": b"\0" * 64,
    "not text": b"\xff\xfe\x80",
    "null": b"null",
    "a list": b"[]",
    "no users": b"{}",
    "users is a list": b'{"users": []}',
}


@pytest.mark.parametrize("content", DAMAGED.values(), ids=DAMAGED)
def test_a_damaged_file_is_an_error(tmp_path, content):
    path = tmp_path / "auth.json"
    path.write_bytes(content)
    with pytest.raises(auth.AccountsFileError, match="auth.json"):
        auth.read_accounts(str(path))
    assert path.read_bytes() == content


def test_a_file_that_cannot_be_opened_is_an_error(tmp_path):
    (tmp_path / "auth.json").mkdir()  # fails to open on every system, also as root
    with pytest.raises(auth.AccountsFileError):
        auth.read_accounts(str(tmp_path / "auth.json"))


def test_a_link_to_a_missing_file_is_an_error(tmp_path):
    link = tmp_path / "auth.json"
    try:
        link.symlink_to(tmp_path / "gone.json")
    except OSError:
        pytest.skip("this account can't create links")
    with pytest.raises(auth.AccountsFileError):
        auth.read_accounts(str(link))


def test_a_new_server_has_no_file_yet(tmp_path):
    assert auth.read_accounts(str(tmp_path / "auth.json")) is None


def test_saved_accounts_are_read_back(app_module, make_user):
    make_user("Admin", username="zzadmin")
    assert list(auth.read_accounts(app_module.AUTH_FILE)["users"]) == ["zzadmin"]
    auth._bind(dict(auth._cfg))  # as at a restart
    assert list(auth.auth_data["users"]) == ["zzadmin"]


@pytest.mark.parametrize("damage", ["cut off", "no users"])
def test_the_service_does_not_start_without_its_accounts(start_service, damage):  # noqa: F811
    path = start_service.log.parent / "auth.json"
    path.parent.mkdir()
    path.write_bytes(DAMAGED[damage])
    result = start_service(json.dumps(start_service.config))
    assert result.returncode == 1
    log = start_service.log.read_text()
    assert "TeleSaved can't start" in log and str(path) in log
    assert "Traceback" not in log + result.stderr
    assert path.read_bytes() == DAMAGED[damage]


async def test_setup_does_not_overwrite_damaged_accounts(client, new_server):  # noqa: F811
    folder = new_server / "library"
    folder.mkdir()
    (folder / "auth.json").write_bytes(DAMAGED["cut off"])
    assert (await client.post("/api/auth/bootstrap", json=ADMIN)).status == 200
    resp = await client.post("/api/setup/save", json=settings(folder))
    assert resp.status == 400 and "auth.json" in (await resp.json())["error"]
    assert (folder / "auth.json").read_bytes() == DAMAGED["cut off"]
    assert not os.path.exists(new_server / "config.json")
