"""The page and its compiled script and stylesheet (frontend/index.html, frontend/static/), served by TeleSaved itself."""

import os

import pytest

FILES = ["/", "/static/app.js", "/static/app.css"]


@pytest.mark.parametrize("path", FILES)
async def test_served_to_everyone(client, app_module, make_user, headers, monkeypatch, path):
    """The sign-in and unlock screens are part of the interface, so nothing may block it."""
    assert (await client.get(path)).status == 200, "before the first account"
    token = make_user("Admin")
    assert (await client.get(path)).status == 200, "signed out"
    monkeypatch.setattr(app_module, "user_has_permission", lambda *a, **k: False)
    assert (await client.get(path, headers=headers(token))).status == 200, "without library access"
    monkeypatch.setattr(app_module, "privacy_is_enabled", lambda: True)
    monkeypatch.setattr(app_module, "is_privacy_unlocked", lambda request: False)
    assert (await client.get(path)).status == 200, "locked"


@pytest.mark.parametrize("path", FILES)
async def test_browser_rechecks_its_copy(client, path):
    first = await client.get(path)
    assert first.headers["Cache-Control"] == "no-cache"
    assert (await client.get(path, headers={"If-None-Match": first.headers["ETag"]})).status == 304


async def test_script_type_does_not_depend_on_the_server(client):
    assert (await client.get("/static/app.js")).headers["Content-Type"] == "text/javascript; charset=utf-8"
    assert (await client.get("/static/app.css")).headers["Content-Type"] == "text/css; charset=utf-8"


async def test_other_static_paths_are_not_found(client):
    # Not the page: a browser would try to run its HTML as a script.
    for path in ("/static/", "/static/nope.js", "/static/..%2fsrc%2fapp.jsx"):
        assert (await client.get(path)).status == 404, path


async def test_a_missing_build_says_which_file(client, app_module, monkeypatch):
    monkeypatch.setattr(app_module, "APP_JS_FILE", os.path.join(app_module.APP_DIR, "frontend", "static", "zz.js"))
    resp = await client.get("/static/app.js")
    assert resp.status == 500 and await resp.text() == "frontend/static/zz.js not found"
