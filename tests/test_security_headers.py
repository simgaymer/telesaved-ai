"""Every response carries the security headers (Epic 7, Story 7.4)."""

import os
import re

import pytest


def check(resp, app_module):
    wrong = {k: resp.headers.getall(k, []) for k, v in app_module.SECURITY_HEADERS.items()
             if resp.headers.getall(k, []) != [v]}
    assert not wrong, f"{resp.status} {resp.method} {resp.url.raw_path}: {wrong}"


def test_the_policy_allows_only_telesaved_itself(app_module):
    policy = app_module.SECURITY_HEADERS["Content-Security-Policy"]
    rules = dict(rule.strip().split(" ", 1) for rule in policy.split(";"))
    assert rules["default-src"] == rules["frame-ancestors"] == "'none'"
    assert set(rules.values()) == {"'self'", "'none'"}, policy


async def test_every_route(client, app_module, make_user, headers):
    """Signed out, every route; signed in, every page and read-only call, so real answers are covered too."""
    admin = headers(make_user("Admin"))
    statuses = set()
    for route in app_module.routes:
        path = re.sub(r"\{[^}:]+(:[^}]*)?\}", "x", route.path)
        for extra in ({}, admin) if route.method == "GET" else ({},):
            resp = await client.request(route.method, path, headers=extra, allow_redirects=False)
            check(resp, app_module)
            statuses.add(resp.status)
    assert {200, 302, 401, 404} <= statuses, statuses


async def test_files_ranges_and_errors(client, app_module, make_user, headers, monkeypatch):
    admin = headers(make_user("Admin"))
    video = "zz-headers/clip.mp4"
    path = os.path.join(app_module.get_download_directory(), video)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"synthetic" * 50)
    monkeypatch.setitem(app_module.tags, video, [])
    etag = (await client.get("/")).headers["ETag"]

    def crash(*args, **kwargs):
        raise RuntimeError("synthetic")

    async def expect(status, method, url, **kwargs):
        resp = await client.request(method, url, **kwargs)
        assert resp.status == status, url
        check(resp, app_module)

    await expect(200, "GET", f"/files/{video}", headers=admin)
    await expect(206, "GET", f"/files/{video}", headers={**admin, "Range": "bytes=0-9"})
    await expect(416, "GET", f"/files/{video}", headers={**admin, "Range": "bytes=9999-"})
    await expect(304, "GET", "/", headers={"If-None-Match": etag})
    await expect(405, "PUT", "/api/health")
    monkeypatch.setattr(app_module, "serve_interface_file", crash)
    await expect(500, "GET", "/")
    monkeypatch.setattr(app_module, "privacy_is_enabled", lambda: True)
    monkeypatch.setattr(app_module, "is_privacy_unlocked", lambda request: False)
    await expect(423, "GET", f"/files/{video}", headers=admin)
