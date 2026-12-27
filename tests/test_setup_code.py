"""The one-time code from the server's log, needed to create the first administrator. Synthetic data only."""

import json
import re

import pytest
from pinned import SETUP_CODE
from test_listen import NOT_HERE, start_service  # noqa: F401 (start_service is a fixture)
from test_media_routes import lib  # noqa: F401 (a fixture)

import telesaved.setup_code as setup_code

ACCOUNT = {"username": "zzadmin", "password": "correct-horse-1"}


def test_codes_are_random_and_easy_to_type():
    codes = {setup_code.new_code() for _ in range(200)}
    assert len(codes) == 200
    assert all(re.fullmatch(r"[A-HJ-NP-Z2-9]{5}-[A-HJ-NP-Z2-9]{5}", code) for code in codes)


@pytest.mark.parametrize("entered,right", [
    ("ABCDE-23456", True), (" abcde 23456 ", True), ("abcde23456", True),
    ("ABCDE-23457", False), ("ABCDE", False), ("", False), ("-", False), ("é", False),
    (None, False), (True, False), (["ABCDE-23456"], False),
])
def test_matches(entered, right):
    assert setup_code.matches(entered, "ABCDE-23456") is right


@pytest.mark.parametrize("body", [
    ACCOUNT, {**ACCOUNT, "setup_code": ""}, {**ACCOUNT, "setup_code": None},
    {**ACCOUNT, "setup_code": SETUP_CODE[:-1] + "9"}, [],
])
async def test_no_account_without_the_code(client, app_module, caplog, body):
    resp = await client.post("/api/auth/bootstrap", json=body)
    text = await resp.text()
    assert resp.status == 403 and "Set-Cookie" not in resp.headers
    assert app_module.auth_data["users"] == {}
    assert SETUP_CODE not in text and SETUP_CODE not in caplog.text


async def test_the_code_creates_the_account_once(client, app_module):
    body = {**ACCOUNT, "setup_code": SETUP_CODE.lower()}
    assert (await client.post("/api/auth/bootstrap", json=body)).status == 200
    assert (await client.post("/api/auth/bootstrap", json={**body, "username": "zzother"})).status == 409
    assert list(app_module.auth_data["users"]) == ["zzadmin"]


@pytest.mark.parametrize("path", ["/api/auth/status", "/api/setup/status", "/api/health", "/"])
async def test_no_page_shows_the_code(client, path):
    resp = await client.get(path)
    assert resp.status == 200 and SETUP_CODE not in await resp.text()


async def test_media_stays_closed_while_there_are_no_accounts(client, lib):  # noqa: F811
    """As after a restart that didn't find auth.json next to an existing library."""
    for url in lib.urls(lib.add("zz-video.mp4")).values():
        resp = await client.get(url)
        assert resp.status == 401, url
        assert (await resp.json())["bootstrap_required"] is True


def test_the_log_shows_the_code_only_without_accounts(app_module, make_user, caplog):
    app_module.announce_setup_code()
    assert f"Setup code: {SETUP_CODE}" in caplog.text
    caplog.clear()
    make_user("Admin")
    app_module.announce_setup_code()
    assert SETUP_CODE not in caplog.text


def test_every_start_has_a_new_code(start_service):  # noqa: F811
    codes = []
    for _ in range(2):  # the address stops each start right after the code is logged
        start_service(json.dumps({**start_service.config, "bind_host": NOT_HERE}))
        codes = re.findall(r"Setup code: (\S+)", start_service.log.read_text())
    assert len(codes) == 2 and codes[0] != codes[1]
