"""Source resolve gate: automatic attempts are capped per process, manual retries bypass the cap,
and Telegram's FloodWait is always honoured.

Telegram is never contacted. A fake client stands in for Telethon and counts get_entity calls; the
refs and ids are invented for the test.
"""

import logging

import pytest
from telethon.errors import FloodWaitError

import telesaved.sources as sources


class _Entity:
    def __init__(self, id, username=None):
        self.id = id
        self.username = username
        self.title = f"Test Channel {id}"


class _FakeClient:
    """get_entity raises the next queued exception, or returns an entity once the queue is empty."""

    def __init__(self, errors=None):
        self.calls = []
        self.errors = list(errors or [])

    async def get_entity(self, ref):
        self.calls.append(ref)
        if self.errors:
            err = self.errors.pop(0)
            if err is not None:
                raise err
        return _Entity(9001, "test_alpha")


class _Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def _flood(seconds):
    return FloodWaitError(request=None, capture=seconds)


def _not_found():
    return ValueError('No user has "test_missing" as username')


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(sources, "_clock", c)
    sources.reset_all_source_resolves()
    yield c
    sources.reset_all_source_resolves()


@pytest.fixture
def fake_client(app_module, clock):
    """Bind a fake Telethon client into sources.py; app.client is restored by the caller's monkeypatch."""
    def _make(errors=None):
        fake = _FakeClient(errors)
        sources._bind_client(fake)
        return fake
    yield _make
    sources._bind_client(None)


async def _auto_attempts(clock, count, ref="@test_missing"):
    """Make ``count`` automatic resolve calls, waiting out the backoff between them."""
    outcomes = []
    for _ in range(count):
        clock.advance(sources.AUTO_RESOLVE_BACKOFF_MAX_SECONDS + 1)
        try:
            await sources.resolve_video_source(ref)
            outcomes.append("ok")
        except sources.SourceResolveSkipped as e:
            outcomes.append(e.reason)
        except Exception:
            outcomes.append("error")
    return outcomes


async def test_sixth_automatic_attempt_is_skipped(fake_client, clock, caplog):
    fake = fake_client([_not_found() for _ in range(10)])
    with caplog.at_level(logging.WARNING, logger="telesaved.sources"):
        outcomes = await _auto_attempts(clock, 7)
    assert sources.MAX_AUTO_RESOLVE_ATTEMPTS == 5
    assert outcomes == ["error"] * 5 + ["capped", "capped"]
    assert len(fake.calls) == 5, "attempts after the cap must not reach Telegram"
    warnings = [r.getMessage() for r in caplog.records if "stopped trying it automatically" in r.getMessage()]
    assert len(warnings) == 1, "the cap is logged once, not on every skipped attempt"
    assert "Retry" in warnings[0] and "@test_missing" in warnings[0]
    status = sources.source_resolve_status(["@test_missing"])["@test_missing"]
    assert status["state"] == "capped" and status["capped"] is True
    assert status["attempts"] == 5 and status["max_attempts"] == 5
    assert "test_missing" in status["last_error"]


async def test_automatic_attempts_back_off_between_failures(fake_client, clock):
    fake = fake_client([_not_found() for _ in range(10)])
    with pytest.raises(ValueError):
        await sources.resolve_video_source("@test_missing")
    # A burst of incoming messages right after a failure must not each re-resolve the source.
    for _ in range(20):
        with pytest.raises(sources.SourceResolveSkipped) as exc:
            await sources.resolve_video_source("@test_missing")
        assert exc.value.reason == "backoff"
    assert len(fake.calls) == 1
    clock.advance(sources.AUTO_RESOLVE_BACKOFF_SECONDS + 1)
    with pytest.raises(ValueError):
        await sources.resolve_video_source("@test_missing")
    assert len(fake.calls) == 2


async def test_manual_retry_bypasses_the_cap_and_resets_the_counter(fake_client, clock):
    fake = fake_client([_not_found() for _ in range(6)])
    assert await _auto_attempts(clock, 6) == ["error"] * 5 + ["capped"]
    assert len(fake.calls) == 5

    # Manual retry still reaches Telegram although the source is capped, with no backoff wait.
    with pytest.raises(ValueError):
        await sources.resolve_video_source("@test_missing", manual=True)
    assert len(fake.calls) == 6
    status = sources.source_resolve_status(["@test_missing"])["@test_missing"]
    assert status["attempts"] == 1 and status["state"] == "failing", "manual retry resets the counter"

    # The reset counter gives automatic attempts a fresh budget: 4 more before the cap again.
    fake.errors = [_not_found() for _ in range(10)]
    assert await _auto_attempts(clock, 5) == ["error"] * 4 + ["capped"]
    assert len(fake.calls) == 10


async def test_manual_retry_that_succeeds_caches_the_source(fake_client, clock):
    fake = fake_client([_not_found() for _ in range(5)])
    await _auto_attempts(clock, 5)
    entity = await sources.resolve_video_source("@test_missing", manual=True)
    assert entity.id == 9001
    assert sources.source_resolve_status(["@test_missing"])["@test_missing"]["state"] == "ok"
    calls = len(fake.calls)
    for _ in range(10):
        assert await sources.resolve_video_source("@test_missing") is entity
    assert len(fake.calls) == calls, "a resolved source is not re-resolved for every message"


async def test_flood_wait_is_honoured_by_every_caller(fake_client, clock, caplog):
    fake = fake_client([_flood(300)])
    with caplog.at_level(logging.WARNING, logger="telesaved.sources"):
        with pytest.raises(FloodWaitError):
            await sources.resolve_video_source("@test_alpha")
    assert any("FloodWait" in r.getMessage() for r in caplog.records)
    assert sources.flood_wait_status()["active"] is True

    # Not retried early: other sources, the same source, and a manual retry all wait it out.
    clock.advance(299)
    for ref, manual in (("@test_alpha", False), ("@test_beta", False), ("@test_alpha", True)):
        with pytest.raises(sources.SourceResolveSkipped) as exc:
            await sources.resolve_video_source(ref, manual=manual)
        assert exc.value.reason == "flood_wait" and exc.value.retry_after >= 1
    assert len(fake.calls) == 1
    assert sources.source_resolve_status(["@test_alpha"])["@test_alpha"]["state"] == "flood_wait"

    # The source's own next automatic attempt is no earlier than the FloodWait either.
    clock.advance(2)
    assert sources.flood_wait_remaining() == 0
    entity = await sources.resolve_video_source("@test_alpha")
    assert entity.id == 9001 and len(fake.calls) == 2


async def test_configured_sources_skip_capped_ones_without_telegram_calls(fake_client, clock, monkeypatch):
    fake = fake_client([_not_found() for _ in range(5)])
    await _auto_attempts(clock, 5)
    monkeypatch.setitem(sources._cfg, "enabled_video_sources", lambda: ["@test_missing"])
    for _ in range(50):   # the live handler runs this for every incoming message
        clock.advance(sources.AUTO_RESOLVE_BACKOFF_MAX_SECONDS + 1)
        assert await sources.configured_source_peer_ids() == set()
    assert len(fake.calls) == 5


def test_flood_wait_seconds_reads_telethon_and_rpc_text():
    assert sources.flood_wait_seconds(_flood(42)) == 42
    assert sources.flood_wait_seconds(RuntimeError("RPCError 420: FLOOD_WAIT_17")) == 17
    assert sources.flood_wait_seconds(ValueError("No user has that username")) is None


# ── HTTP: status on the Sources page and the Retry now control ──────────────────

async def test_sources_api_shows_capped_state(client, make_user, headers, fake_client, clock, monkeypatch, app_module):
    fake_client([_not_found() for _ in range(5)])
    await _auto_attempts(clock, 5)
    monkeypatch.setitem(app_module.settings_data, "video_sources", ["@test_missing"])
    monkeypatch.setitem(app_module.settings_data, "source_profiles", {})
    body = await (await client.get("/api/sources", headers=headers(make_user("Admin")))).json()
    assert body["max_resolve_attempts"] == 5
    assert body["resolve_status"]["@test_missing"]["state"] == "capped"
    assert body["flood_wait"]["active"] is False


async def test_retry_endpoint_bypasses_the_cap(client, make_user, headers, fake_client, clock, monkeypatch, app_module):
    fake = fake_client([_not_found() for _ in range(5)])
    await _auto_attempts(clock, 5)
    monkeypatch.setattr(app_module, "client", fake)
    resp = await client.post("/api/sources/retry", json={"ref": "@test_missing"}, headers=headers(make_user("Admin")))
    assert resp.status == 200, await resp.text()
    body = await resp.json()
    assert body["ok"] is True and body["resolve_status"]["@test_missing"]["state"] == "ok"
    assert len(fake.calls) == 6


async def test_retry_endpoint_honours_flood_wait(client, make_user, headers, fake_client, clock, monkeypatch, app_module):
    fake = fake_client([_flood(600)])
    with pytest.raises(FloodWaitError):
        await sources.resolve_video_source("@test_alpha")
    monkeypatch.setattr(app_module, "client", fake)
    resp = await client.post("/api/sources/retry", json={"ref": "@test_alpha"}, headers=headers(make_user("Admin")))
    assert resp.status == 429
    assert int(resp.headers["Retry-After"]) >= 599
    assert len(fake.calls) == 1


async def test_retry_endpoint_needs_sources_manage(client, make_user, headers):
    resp = await client.post("/api/sources/retry", json={"ref": "@test_alpha"}, headers=headers(make_user("Users")))
    assert resp.status == 403


async def test_adding_a_source_resets_its_counter(client, make_user, headers, fake_client, clock, monkeypatch, app_module):
    fake = fake_client([_not_found() for _ in range(5)])
    await _auto_attempts(clock, 5, ref="@test_gamma")
    assert sources.source_resolve_status(["@test_gamma"])["@test_gamma"]["state"] == "capped"
    monkeypatch.setitem(app_module.settings_data, "video_sources", ["me"])
    monkeypatch.setitem(app_module.settings_data, "source_profiles", {})
    monkeypatch.setattr(app_module, "save_settings", lambda *a, **k: None)
    # app.client stays None, so no background resolve is started; the counter is still reset.
    resp = await client.post("/api/sources", json={"profiles": [{"ref": "me"}, {"ref": "@test_gamma"}]},
                             headers=headers(make_user("Admin")))
    assert resp.status == 200, await resp.text()
    status = (await resp.json())["resolve_status"]["@test_gamma"]
    assert status["state"] == "pending" and status["attempts"] == 0
    assert len(fake.calls) == 5
