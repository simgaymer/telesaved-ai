"""Concurrent downloads: the limit is a setting (default 3), it can change while downloads run, scans
download side by side up to it, one message never downloads twice, and a FloodWait during a download
stops further downloads.

Telegram is never contacted. Messages are small fakes with invented ids; nothing is downloaded.
"""

import asyncio

import pytest
from telethon.errors import FloodWaitError

import telesaved.sources as sources


class _Msg:
    """Just enough of a Telethon message for the download path. ids are invented."""

    def __init__(self, id, error=None):
        self.id = id
        self.peer_id = None
        self.chat_id = None
        self.date = None
        self.error = error
        self.download_calls = 0

    async def download_media(self, file=None, progress_callback=None):
        self.download_calls += 1
        if self.error is not None:
            raise self.error
        return None


class _Tracker:
    """A stand-in for process_message that records how many run at once."""

    def __init__(self, delay=0.02):
        self.delay = delay
        self.running = 0
        self.peak = 0
        self.done = []

    async def __call__(self, message, source_ref="me", source_title=""):
        self.running += 1
        self.peak = max(self.peak, self.running)
        try:
            await asyncio.sleep(self.delay)
            self.done.append(message.id)
        finally:
            self.running -= 1


@pytest.fixture
def restore_limit(app_module):
    before = sources.sem.limit
    yield
    sources.set_download_concurrency(before)
    app_module.settings_data.pop("download_concurrency", None)


@pytest.fixture
def no_flood():
    sources.reset_all_source_resolves()
    yield
    sources.reset_all_source_resolves()


# ── the setting ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw, expected", [
    (None, 3), ("", 3), ("abc", 3), ("4", 4), (7, 7), (0, 1), (-2, 1), (99, 10), (" 5 ", 5),
])
def test_clean_download_concurrency(raw, expected):
    assert sources.clean_download_concurrency(raw) == expected


def test_default_is_three(app_module, monkeypatch, restore_limit):
    monkeypatch.delenv("TELESAVED_DOWNLOAD_CONCURRENCY", raising=False)
    app_module.settings_data.pop("download_concurrency", None)
    assert sources.DOWNLOAD_CONCURRENCY_DEFAULT == 3
    assert app_module.get_download_concurrency() == 3


def test_environment_sets_the_starting_value_and_the_saved_setting_wins(app_module, monkeypatch, restore_limit):
    monkeypatch.setenv("TELESAVED_DOWNLOAD_CONCURRENCY", "6")
    app_module.settings_data.pop("download_concurrency", None)
    assert app_module.get_download_concurrency() == 6
    app_module.settings_data["download_concurrency"] = 2
    assert app_module.get_download_concurrency() == 2


# ── the limiter ──────────────────────────────────────────────────────────────────────────────

async def test_limiter_never_runs_more_than_its_limit():
    limiter = sources.DownloadLimiter(3)
    tracker = _Tracker()

    async def one(i):
        async with limiter:
            await tracker(_Msg(i))

    await asyncio.gather(*(one(i) for i in range(9)))
    assert tracker.peak == 3
    assert sorted(tracker.done) == list(range(9))
    assert limiter.active == 0


async def test_raising_the_limit_starts_waiting_downloads_at_once():
    limiter = sources.DownloadLimiter(1)
    gate = asyncio.Event()
    started = []

    async def one(i):
        async with limiter:
            started.append(i)
            await gate.wait()

    tasks = [asyncio.create_task(one(i)) for i in range(4)]
    await asyncio.sleep(0.01)
    assert len(started) == 1 and limiter.waiting == 3
    limiter.set_limit(3)
    await asyncio.sleep(0.01)
    assert len(started) == 3
    gate.set()
    await asyncio.gather(*tasks)
    assert sorted(started) == [0, 1, 2, 3]


async def test_lowering_the_limit_lets_running_downloads_finish():
    limiter = sources.DownloadLimiter(3)
    gate = asyncio.Event()
    tracker_started = []

    async def one(i):
        async with limiter:
            tracker_started.append(i)
            await gate.wait()

    tasks = [asyncio.create_task(one(i)) for i in range(3)]
    await asyncio.sleep(0.01)
    limiter.set_limit(1)
    late = asyncio.create_task(one(99))
    await asyncio.sleep(0.01)
    assert limiter.active == 3 and 99 not in tracker_started
    gate.set()
    await asyncio.gather(*tasks, late)
    assert 99 in tracker_started and limiter.active == 0


async def test_a_cancelled_waiter_does_not_strand_the_next_one():
    limiter = sources.DownloadLimiter(1)
    await limiter.acquire()
    first = asyncio.create_task(limiter.acquire())
    second = asyncio.create_task(limiter.acquire())
    await asyncio.sleep(0.01)
    limiter.release()        # wakes `first` ...
    first.cancel()           # ... which is cancelled before it can take the slot
    await asyncio.sleep(0.01)
    assert second.done() and limiter.active == 1
    limiter.release()


# ── scans download side by side ──────────────────────────────────────────────────────────────

async def test_batch_downloads_side_by_side_up_to_the_limit(app_module):
    tracker = _Tracker()
    batch = sources.DownloadBatch(tracker, limiter=sources.DownloadLimiter(3))
    for i in range(900001, 900010):
        await batch.submit(_Msg(i), source_ref="test-source", source_title="Test Source")
        assert batch.running <= 3        # the scan reads ahead only as far as it can download
    await batch.drain()
    assert tracker.peak == 3
    assert sorted(tracker.done) == list(range(900001, 900010))
    assert batch.submitted == 9 and batch.running == 0


async def test_batch_with_a_limit_of_one_downloads_one_at_a_time(app_module):
    tracker = _Tracker(delay=0.005)
    batch = sources.DownloadBatch(tracker, limiter=sources.DownloadLimiter(1))
    for i in range(900101, 900105):
        await batch.submit(_Msg(i))
    await batch.drain()
    assert tracker.peak == 1 and len(tracker.done) == 4


async def test_batch_skips_messages_already_downloaded(app_module, monkeypatch):
    seen = _Msg(900201)
    monkeypatch.setattr(app_module, "state_ids", app_module.state_ids)   # restored after the test
    app_module.state_ids.add(sources.message_unique_id(seen))
    try:
        tracker = _Tracker(delay=0)
        batch = sources.DownloadBatch(tracker)
        assert await batch.submit(seen) is False
        assert await batch.submit(_Msg(900202)) is True
        await batch.drain()
        assert tracker.done == [900202]
    finally:
        app_module.state_ids.discard(sources.message_unique_id(seen))


async def test_batch_error_in_one_download_does_not_stop_the_others(app_module):
    async def process(message, source_ref="me", source_title=""):
        if message.id == 900302:
            raise RuntimeError("synthetic failure")

    batch = sources.DownloadBatch(process, limiter=sources.DownloadLimiter(3))
    for i in (900301, 900302, 900303):
        await batch.submit(_Msg(i))
    await batch.drain()
    assert batch.errors == 1 and batch.submitted == 3


async def test_cancel_stops_running_downloads(app_module):
    gate = asyncio.Event()

    async def process(message, source_ref="me", source_title=""):
        await gate.wait()

    batch = sources.DownloadBatch(process, limiter=sources.DownloadLimiter(3))
    for i in (900401, 900402):
        await batch.submit(_Msg(i))
    await batch.cancel()
    assert batch.running == 0


# ── one message, one download ───────────────────────────────────────────────────────────────

async def test_the_same_message_is_never_downloaded_twice_at_once(app_module, monkeypatch):
    calls = []

    async def slow(message, source_ref="me", source_title=""):
        calls.append(message.id)
        await asyncio.sleep(0.02)

    monkeypatch.setattr(sources, "_process_message", slow)
    msg = _Msg(900501)
    await asyncio.gather(sources.process_message(msg), sources.process_message(msg))
    assert calls == [900501]
    assert sources.message_unique_id(msg) not in sources._downloads_inflight
    await sources.process_message(msg)      # once finished, it can be handled again
    assert calls == [900501, 900501]


# ── FloodWait during a download ──────────────────────────────────────────────────────────────

@pytest.fixture
def download_path(app_module, monkeypatch, tmp_path, no_flood):
    """The real process_message with source checks, disk checks and the folder made synthetic."""
    monkeypatch.setitem(sources._cfg, "get_source_profile", lambda ref, title=None: {"title": "Test Source"})
    monkeypatch.setitem(sources._cfg, "source_allows_message", lambda message, profile: (True, ""))
    monkeypatch.setitem(sources._cfg, "refresh_storage_download_mode", lambda: None)
    monkeypatch.setitem(sources._cfg, "download_control", {"mode": "running", "reason": ""})
    monkeypatch.setitem(sources._cfg, "get_download_directory", lambda: str(tmp_path))
    monkeypatch.setitem(sources._cfg, "safe_source_subdir", lambda value: "")
    return tmp_path


async def test_a_floodwait_during_a_download_stops_the_next_downloads(app_module, download_path):
    flooded = _Msg(900601, error=FloodWaitError(request=None, capture=120))
    await sources.process_message(flooded, source_ref="test-source", source_title="Test Source")
    assert flooded.download_calls == 1
    assert sources.flood_wait_remaining() > 0

    after = _Msg(900602)
    await sources.process_message(after, source_ref="test-source", source_title="Test Source")
    assert after.download_calls == 0          # skipped: no file request while Telegram asks us to wait


async def test_download_status_is_keyed_by_message_key(app_module, download_path):
    msg = _Msg(900701)
    await sources.process_message(msg, source_ref="test-source", source_title="Test Source")
    assert msg.download_calls == 1
    assert sources.message_unique_id(msg) not in app_module.download_status
    assert str(msg.id) not in app_module.download_status


# ── System Settings API ──────────────────────────────────────────────────────────────────────

async def test_admin_can_read_and_change_the_limit(client, make_user, headers, app_module, restore_limit):
    token = make_user("Admin")
    resp = await client.get("/api/admin/system", headers=headers(token))
    assert resp.status == 200
    body = await resp.json()
    assert body["download_concurrency_min"] == 1 and body["download_concurrency_max"] == 10
    assert 1 <= body["download_concurrency"] <= 10
    assert "downloads_active" in body and "downloads_waiting" in body

    payload = {"auto_refresh": "10", "download_directory": body["download_directory"], "download_concurrency": 5}
    resp = await client.post("/api/admin/system", json=payload, headers=headers(token))
    assert resp.status == 200, await resp.text()
    assert sources.sem.limit == 5                       # applied at once, no restart
    assert app_module.settings_data["download_concurrency"] == 5
    body = await (await client.get("/api/admin/system", headers=headers(token))).json()
    assert body["download_concurrency"] == 5


@pytest.mark.parametrize("bad", [0, 11, -1, "abc", "", None, 2.5])
async def test_out_of_range_limits_are_refused(client, make_user, headers, app_module, restore_limit, bad):
    token = make_user("Admin")
    before = sources.sem.limit
    body = await (await client.get("/api/admin/system", headers=headers(token))).json()
    payload = {"auto_refresh": "10", "download_directory": body["download_directory"], "download_concurrency": bad}
    resp = await client.post("/api/admin/system", json=payload, headers=headers(token))
    assert resp.status == 400
    assert sources.sem.limit == before


async def test_saving_without_the_field_keeps_the_limit(client, make_user, headers, app_module, restore_limit):
    token = make_user("Admin")
    sources.set_download_concurrency(4)
    body = await (await client.get("/api/admin/system", headers=headers(token))).json()
    resp = await client.post("/api/admin/system", json={"auto_refresh": "10",
                             "download_directory": body["download_directory"]}, headers=headers(token))
    assert resp.status == 200
    assert sources.sem.limit == 4


async def test_viewers_cannot_change_the_limit(client, make_user, headers, restore_limit):
    token = make_user("Viewer")
    resp = await client.post("/api/admin/system", json={"download_concurrency": 9}, headers=headers(token))
    assert resp.status in (401, 403)
    assert sources.sem.limit != 9
