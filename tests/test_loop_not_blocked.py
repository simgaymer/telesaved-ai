"""The server must keep answering while videos are analyzed and the library is saved.

A save writes only what changed, the JSON copy is written separately, and the slow steps after a
download run in a thread, one video at a time. Synthetic videos and invented ids only; Telegram is
never contacted and no model runs.
"""

import asyncio
import json
import threading
import time

import pytest

import telesaved.pipeline as pipeline
import telesaved.sources as sources

PREFIX = "zz-synth-loop/"


@pytest.fixture
def state(app_module):
    st = app_module._state
    before = (set(st.tags), set(st.state_ids), set(st.state_hashes))
    st.save_state()
    yield st
    for store in (st.tags, st.scores_store, st.embeddings_store, st.metadata_store):
        for path in [p for p in store if p not in before[0]]:
            store.pop(path)
    st.state_ids.intersection_update(before[1])
    st.state_hashes.intersection_update(before[2])
    st._saved.forget()
    st.save_state()


def add(st, name, value=0.25):
    path = PREFIX + name
    st.tags[path] = ["synthtag"]
    st.scores_store[path] = {"synthtag": 0.5}
    st.embeddings_store[path] = [value] * 4
    st.metadata_store[path] = {"title": "synthetic"}
    return path


def row(st, path):
    with st.sqlite_connect() as conn:
        found = conn.execute("SELECT * FROM videos WHERE path = ?", (path,)).fetchone()
    return found and dict(found)


@pytest.fixture
def writes(state, monkeypatch):
    """The changing SQL statements sent to the database."""
    seen = []
    real = state.sqlite_connect

    def connect():
        conn = real()
        conn.set_trace_callback(lambda sql: seen.append(" ".join(sql.split())))
        return conn

    monkeypatch.setattr(state, "sqlite_connect", connect)
    return lambda: [s for s in seen if s.startswith(("INSERT INTO videos", "UPDATE videos", "DELETE", "INSERT OR REPLACE INTO message_ids",
                                                     "INSERT OR REPLACE INTO content_hashes"))]


# ── a save writes only what changed ──────────────────────────────────────────────────────────

def test_an_unchanged_library_writes_no_rows(state, writes):
    add(state, "a.mp4")
    state.state_ids.add("zz:1")
    state.state_hashes.add("zz-hash-1")
    state.save_state()
    count = len(writes())
    assert count >= 3
    state.save_state()
    assert len(writes()) == count


def test_a_metadata_change_writes_one_row_without_its_embedding(state, writes):
    paths = [add(state, f"m{i}.mp4") for i in range(4)]
    state.save_state()
    count = len(writes())
    state.metadata_store[paths[2]]["playback_position"] = 12.5      # changed in place, like the player does
    state.save_state()
    new = writes()[count:]
    assert len(new) == 1 and new[0].startswith("UPDATE videos") and "embedding" not in new[0]
    saved = row(state, paths[2])
    assert json.loads(saved["metadata_json"])["playback_position"] == 12.5
    assert json.loads(saved["embedding_json"]) == [0.25] * 4


@pytest.mark.parametrize("change", ["tags", "scores", "embedding"])
def test_every_kind_of_change_is_saved(state, change):
    path = add(state, "c.mp4")
    state.save_state()
    if change == "tags":
        state.tags[path].append("other")
    elif change == "scores":
        state.scores_store[path]["other"] = 0.75
    else:
        state.embeddings_store[path] = [0.75] * 4
    state.save_state()
    saved = row(state, path)
    assert json.loads(saved["tags_json"]) == state.tags[path]
    assert json.loads(saved["scores_json"]) == state.scores_store[path]
    assert json.loads(saved["embedding_json"]) == state.embeddings_store[path]


def test_a_video_deleted_and_added_again_is_saved_again(state):
    path = add(state, "back.mp4")
    state.save_state()
    kept = state.tags.pop(path)
    state.save_state()
    assert row(state, path) is None
    state.tags[path] = kept
    state.save_state()
    assert json.loads(row(state, path)["embedding_json"]) == [0.25] * 4


def test_a_row_missing_from_the_database_is_written_again(state):
    path = add(state, "lost.mp4")
    state.save_state()
    with state.sqlite_connect() as conn:
        conn.execute("DELETE FROM videos WHERE path = ?", (path,))
        conn.commit()
    state.save_state()
    assert json.loads(row(state, path)["embedding_json"]) == [0.25] * 4


def test_removed_ids_and_hashes_leave_the_database(state):
    state.state_ids.update({"zz:1", "zz:2"})
    state.state_hashes.update({"zz-h1", "zz-h2"})
    state.save_state()
    state.state_ids.discard("zz:1")
    state.state_hashes.discard("zz-h1")
    state.save_state()
    loaded = state.load_state_from_sqlite()
    assert "zz:2" in loaded["ids"] and "zz:1" not in loaded["ids"]
    assert "zz-h2" in loaded["hashes"] and "zz-h1" not in loaded["hashes"]


def test_a_failed_save_is_repeated_in_full(state, monkeypatch):
    path = add(state, "fail.mp4")
    real = state._save_set
    monkeypatch.setattr(state, "_save_set", lambda *a: (_ for _ in ()).throw(RuntimeError("disk full")))
    with pytest.raises(RuntimeError):
        state.save_state()
    monkeypatch.setattr(state, "_save_set", real)
    state.save_state()
    assert row(state, path) is not None


def test_a_restored_database_is_not_mistaken_for_the_saved_one(state, tmp_path):
    path = add(state, "restore.mp4")
    state.save_state()
    old = str(tmp_path / "old.db")
    state.copy_database(old)
    state.tags[path] = ["newer"]
    state.save_state()
    state.replace_database(old)
    state.save_state()          # memory still holds the newer tags
    assert json.loads(row(state, path)["tags_json"]) == ["newer"]


def test_nothing_is_rewritten_after_a_start(state, writes):
    add(state, "start.mp4")
    state.state_ids.add("zz:start")
    state.save_state()
    state._saved.forget()
    state._rebind(state.load_state_from_sqlite())
    count = len(writes())
    state.save_state()
    assert len(writes()) == count


def test_the_library_may_change_while_it_is_saved(state):
    for i in range(300):
        add(state, f"busy{i}.mp4")
    errors, stop = [], threading.Event()

    def saver():
        while not stop.is_set():
            try:
                state.save_state()
            except Exception as e:      # "dictionary changed size during iteration"
                errors.append(e)
                return

    threads = [threading.Thread(target=saver) for _ in range(2)]
    for t in threads:
        t.start()
    end = time.monotonic() + 1.5
    i = 0
    while time.monotonic() < end and not errors:
        i += 1
        path = add(state, f"extra{i % 50}.mp4", i)
        state.metadata_store[path][f"k{i}"] = i
        if i % 3 == 0:
            for store in (state.tags, state.scores_store, state.embeddings_store, state.metadata_store):
                store.pop(path, None)
    stop.set()
    for t in threads:
        t.join()
    assert errors == []
    state.save_state()
    loaded = state.load_state_from_sqlite()
    assert loaded["tags"] == state.tags and loaded["embeddings"] == state.embeddings_store


def test_a_save_holds_the_library_as_it_was_when_it_started(state, monkeypatch):
    paths = [add(state, f"deleted{i}.mp4") for i in range(3)]
    real, stores = state._digest, (state.tags, state.scores_store, state.embeddings_store, state.metadata_store)

    def delete_everything_then_digest(*texts):
        for store in stores:
            for path in paths:
                store.pop(path, None)
        return real(*texts)

    monkeypatch.setattr(state, "_digest", delete_everything_then_digest)
    state.save_state()
    for path in paths:
        saved = row(state, path)
        assert json.loads(saved["tags_json"]) == ["synthtag"] and json.loads(saved["embedding_json"]) == [0.25] * 4
        assert json.loads(saved["scores_json"]) and json.loads(saved["metadata_json"])


# ── the JSON copy ────────────────────────────────────────────────────────────────────────────

def test_the_json_copy_is_written_later_and_only_after_a_change(state, app_module):
    path = add(state, "copy.mp4")
    state.write_due_snapshot()
    state.save_state()
    assert state.write_due_snapshot() is True
    with open(app_module.STATE_FILE, encoding="utf-8") as f:
        copy = json.load(f)
    assert copy["tags"] == state.tags and copy["embeddings"][path] == [0.25] * 4
    assert copy["metadata"] == state.metadata_store and copy["scores"] == state.scores_store
    assert set(copy["ids"]) == state.state_ids and set(copy["hashes"]) == state.state_hashes
    assert state.write_due_snapshot() is False


def test_a_failed_json_copy_is_tried_again(state, monkeypatch):
    state.save_state()
    with monkeypatch.context() as m:
        m.setattr(state, "write_legacy_state_snapshot", lambda *a: (_ for _ in ()).throw(OSError("disk full")))
        with pytest.raises(OSError):
            state.write_due_snapshot()
    assert state.write_due_snapshot() is True


def test_a_backup_holds_an_up_to_date_json_copy(state, app_module):
    import zipfile
    path = add(state, "backup.mp4")
    info = app_module.create_metadata_backup("synthetic")
    with zipfile.ZipFile(app_module.safe_join(app_module.BACKUP_PATH, info["filename"])) as zf:
        assert path in json.loads(zf.read("state.json"))["tags"]


# ── after a download ─────────────────────────────────────────────────────────────────────────

class _Msg:
    """A fake Telegram message whose download is a small made-up file."""

    def __init__(self, id, folder, content=b"synthetic"):
        self.id, self.folder, self.content = id, folder, content
        self.peer_id = self.chat_id = self.date = None

    async def download_media(self, file=None, progress_callback=None):
        target = self.folder / f"synthetic-{self.id}.mp4"
        target.write_bytes(self.content)
        for done in range(1, 101):
            progress_callback(done, 100)
        return str(target)


@pytest.fixture
def ingest(app_module, state, monkeypatch, tmp_path):
    """The real process_message with the models, ffprobe, the index and the source checks replaced."""
    calls = {"running": 0, "peak": 0, "threads": [], "tagged": [], "hold": 0.0, "job_updates": 0}
    main = threading.get_ident()

    def fused_tag(path, rel_path=None):
        calls["running"] += 1
        calls["peak"] = max(calls["peak"], calls["running"])
        calls["threads"].append(threading.get_ident() != main)
        time.sleep(calls["hold"])
        calls["tagged"].append(rel_path)
        calls["running"] -= 1
        return ["Clip"], {"Clip": 1.0}, [0.5] * 4

    def off_loop(name, result):
        def call(*args):
            assert threading.get_ident() != main, f"{name} ran on the event loop"
            return result(*args)
        return call

    real_update = sources._cfg["update_job"]

    def update_job(*args, **kw):
        calls["job_updates"] += 1
        return real_update(*args, **kw)

    async def no_payload(*args, **kw):
        return {}

    for name, value in {
        "get_source_profile": lambda ref, title=None: {"title": "Test Source", "preserve_telegram_metadata": False},
        "source_allows_message": lambda message, profile: (True, ""),
        "refresh_storage_download_mode": lambda: None,
        "download_control": {"mode": "running", "reason": ""},
        "get_download_directory": lambda: str(tmp_path),
        "safe_source_subdir": lambda value: "",
        "fused_tag": fused_tag,
        "file_hash": off_loop("file_hash", sources._cfg["file_hash"]),
        "save_state": off_loop("save_state", state.save_state),
        "get_video_duration_seconds": off_loop("ffprobe", lambda path: 12.0),
        "build_faiss_index": off_loop("the index", lambda: ("index", [p for p, e in dict(state.embeddings_store).items() if e])),
        "_persist_faiss_index": off_loop("the index file", lambda index, keys: None),
        "queue_playback_copy": lambda rel: False,
        "update_job": update_job,
    }.items():
        monkeypatch.setitem(sources._cfg, name, value)
    calls["msg"] = lambda id, content=None: _Msg(id, tmp_path, content or f"synthetic {id}".encode())
    calls["folder"] = tmp_path
    sources.reset_all_source_resolves()
    return calls


def process(msg):
    return sources.process_message(msg, source_ref="test-source", source_title="Test Source")


async def test_the_server_answers_while_a_video_is_analyzed(ingest, client, state):
    ingest["hold"] = 0.8
    task = asyncio.create_task(process(ingest["msg"](910001)))
    slowest, during = 0.0, 0
    while not task.done():
        busy = ingest["running"]
        start = time.monotonic()
        assert (await client.get("/api/health")).status == 200
        slowest = max(slowest, time.monotonic() - start)
        during += busy
        await asyncio.sleep(0.01)
    index, keys = await task
    assert during >= 5 and slowest < 0.4
    assert ingest["threads"] == [True]
    assert "synthetic-910001.mp4" in keys and row(state, "synthetic-910001.mp4") is not None


async def test_videos_are_analyzed_one_at_a_time(ingest):
    ingest["hold"] = 0.05
    await asyncio.gather(*(process(ingest["msg"](910100 + i)) for i in range(3)))
    assert len(ingest["tagged"]) == 3 and ingest["peak"] == 1


async def test_two_copies_arriving_together_are_kept_once(ingest, state):
    ingest["hold"] = 0.05
    await asyncio.gather(process(ingest["msg"](910201, b"same")), process(ingest["msg"](910202, b"same")))
    assert len(ingest["tagged"]) == 1
    assert len(list(ingest["folder"].glob("*.mp4"))) == 1


async def test_a_stopped_scan_still_finishes_a_downloaded_video(ingest, state):
    ingest["hold"] = 0.2
    task = asyncio.create_task(process(ingest["msg"](910301)))
    while not ingest["running"]:
        await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    path = "synthetic-910301.mp4"
    assert row(state, path) is not None and state.embeddings_store[path] == [0.5] * 4
    assert sources._indexing.active == 0


async def test_a_video_deleted_during_indexing_is_not_left_searchable(ingest, state, monkeypatch):
    other = add(state, "deleted-meanwhile.mp4")
    builds = []

    def build():
        keys = list(state.embeddings_store)
        builds.append(keys)
        state.embeddings_store.pop(other, None)
        return "index", keys

    monkeypatch.setitem(sources._cfg, "build_faiss_index", build)
    index, keys = await process(ingest["msg"](910401))
    assert len(builds) == 2 and other not in keys


async def test_a_failed_analysis_still_indexes_the_video(ingest, state, monkeypatch):
    def broken(path, rel_path=None):
        raise RuntimeError("no frames")

    monkeypatch.setitem(sources._cfg, "fused_tag", broken)
    assert await process(ingest["msg"](910501)) is not None
    assert state.tags["synthetic-910501.mp4"] == ["Clip"]


async def test_download_progress_does_not_rewrite_the_job_file_each_time(ingest):
    await process(ingest["msg"](910601))
    assert ingest["job_updates"] < 10       # the fake download reports 100 times


def test_only_one_video_is_analyzed_at_a_time_across_threads(monkeypatch):
    running, peak = [], []

    def one(path, rel_path, use_learned):
        running.append(path)
        peak.append(len(running))
        time.sleep(0.03)
        running.remove(path)

    monkeypatch.setattr(pipeline, "_fused_tag", one)
    threads = [threading.Thread(target=pipeline.fused_tag, args=(f"synthetic{i}.mp4",)) for i in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak == [1, 1, 1]


# ── saves from the interface ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("url, body", [
    ("playback", {"position": 5, "duration": 60}), ("watched", {"watched": True}),
    ("watch-later", {"watch_later": True}), ("notes", {"notes": "synthetic"}), ("personal", {"rating": 4}),
])
async def test_saving_from_a_page_does_not_stop_the_server(client, make_user, headers, app_module, state, monkeypatch, url, body):
    path = add(state, "page.mp4")
    threads = []
    monkeypatch.setattr(app_module, "save_state", lambda: threads.append(threading.current_thread()))
    resp = await client.post(f"/api/item/{path}/{url}", json=body, headers=headers(make_user("Admin")))
    assert resp.status == 200
    assert threads and threads[0] is not threading.main_thread()
