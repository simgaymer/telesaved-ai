"""Sources page backend: conversation picker, per-source download rules, and backfill.

Telegram is never contacted: the harness keeps app.client None, and the picker test swaps in a
fake client whose conversations are invented for the test."""

import pytest

RULES = {
    "start_date": "2026-01-15",
    "lookback_days": "30",
    "min_size_mb": "5",
    "max_size_mb": "2000",
    "max_messages_per_run": "750",
    "destination_subdir": "Sources/Test Channel",
    "sync_enabled": False,
    "auto_tag": False,
    "preserve_reactions": False,
    "apply_source_tag": True,
    "source_tag": "TestChannel",
    "notes": "synthetic",
}


@pytest.fixture
def restore_sources(app_module):
    """Put video_sources / source_profiles back exactly as they were."""
    import copy
    before = {k: copy.deepcopy(app_module.settings_data.get(k)) for k in ("video_sources", "source_profiles")}
    yield
    for key, value in before.items():
        if value is None:
            app_module.settings_data.pop(key, None)
        else:
            app_module.settings_data[key] = value
    app_module.save_settings()


class _Entity:
    def __init__(self, id, username=None):
        self.id = id
        self.username = username


class _Dialog:
    def __init__(self, name, entity, kind):
        self.name = name
        self.entity = entity
        self.is_channel = kind == "channel"
        self.is_group = kind == "group"
        self.is_user = kind == "user"


class _FakeClient:
    def __init__(self, dialogs):
        self._dialogs = dialogs

    async def iter_dialogs(self, limit=None):
        for d in self._dialogs:
            yield d


async def test_picker_lists_conversations(client, make_user, headers, app_module, monkeypatch):
    fake = _FakeClient([
        _Dialog("Test Channel Alpha", _Entity(1001, "test_alpha"), "channel"),
        _Dialog("Test Group Beta", _Entity(1002), "group"),
        _Dialog("Test Person", _Entity(1003, "test_person"), "user"),
    ])
    monkeypatch.setattr(app_module, "client", fake)
    body = await (await client.get("/api/sources", headers=headers(make_user("Admin")))).json()
    by_title = {d["title"]: d for d in body["dialogs"]}
    assert by_title["Saved Messages"]["ref"] == "me"
    assert by_title["Test Channel Alpha"]["ref"] == "@test_alpha"
    assert by_title["Test Channel Alpha"]["kind"] == "channel"
    assert by_title["Test Group Beta"]["kind"] == "group"
    assert by_title["Test Person"]["kind"] == "user"
    assert body["error"] == ""


async def test_picker_explains_why_it_is_empty(client, make_user, headers):
    # Under test app.client is None, exactly the "Telegram not configured" case.
    body = await (await client.get("/api/sources", headers=headers(make_user("Admin")))).json()
    assert [d["ref"] for d in body["dialogs"]] == ["me"]
    assert "Telegram" in body["error"]


async def test_rules_round_trip_and_unshown_fields_survive(client, make_user, headers, restore_sources):
    token = make_user("Admin")
    current = (await (await client.get("/api/sources", headers=headers(token))).json())["profiles"]
    new = {"ref": "@test_alpha", "title": "Test Channel Alpha", **RULES, "pipeline_mode": "backfill"}
    resp = await client.post("/api/sources", json={"profiles": [*current.values(), new]}, headers=headers(token))
    assert resp.status == 200, await resp.text()

    profiles = (await (await client.get("/api/sources", headers=headers(token))).json())["profiles"]
    saved = profiles["@test_alpha"]
    for key, value in RULES.items():
        assert saved[key] == value, key
    assert saved["pipeline_mode"] == "backfill"         # not shown in the UI, must not be lost
    for ref in current:                                  # adding one must not drop the others
        assert ref in profiles


async def test_t_me_link_is_normalized_on_save(client, make_user, headers, restore_sources):
    token = make_user("Admin")
    resp = await client.post("/api/sources", json={"profiles": [{"ref": "https://t.me/test_alpha"}]}, headers=headers(token))
    assert list((await resp.json())["profiles"]) == ["@test_alpha"]


async def test_backfill_queues_a_job_with_the_requested_count(client, make_user, headers, app_module):
    resp = await client.post("/api/admin/source-pipelines/run", json={"source_ref": "@test_alpha", "max_messages": "250"},
                             headers=headers(make_user("Admin")))
    assert resp.status == 200, await resp.text()
    job = (await resp.json())["job"]
    assert job["metadata"] == {"source_ref": "@test_alpha", "max_messages": 250}


async def test_backfill_needs_system_admin(client, make_user, headers):
    resp = await client.post("/api/admin/source-pipelines/run", json={"source_ref": "me"}, headers=headers(make_user("Users")))
    assert resp.status == 403


def test_rules_are_enforced_on_messages(app_module):
    """The page's download rules are the ones source_allows_message applies."""
    from datetime import datetime, timedelta, timezone

    class Msg:
        def __init__(self, days_old, size_mb):
            self.date = datetime.now(timezone.utc) - timedelta(days=days_old)
            self.file = type("F", (), {"size": int(size_mb * 1024 * 1024)})()

    profile = {**app_module.default_source_profile("@test_alpha"), "lookback_days": "30", "min_size_mb": "5", "max_size_mb": "100"}
    assert app_module.source_allows_message(Msg(1, 50), profile)[0]
    assert not app_module.source_allows_message(Msg(45, 50), profile)[0]   # older than lookback
    assert not app_module.source_allows_message(Msg(1, 1), profile)[0]     # below minimum
    assert not app_module.source_allows_message(Msg(1, 500), profile)[0]   # above maximum
    assert not app_module.source_allows_message(Msg(1, 50), {**profile, "download_videos": False})[0]
