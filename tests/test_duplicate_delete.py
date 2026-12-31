"""Deleting all exact duplicates: the server keeps answering, and one copy always stays.

Synthetic data only."""

import asyncio
import os
import shutil
import threading

import pytest

CONTENT = b"zz synthetic video " * 50


@pytest.fixture
def library(app_module, monkeypatch):
    """add(path, content) puts a synthetic video in the library."""
    app = app_module
    monkeypatch.setattr(app, "build_faiss_index", lambda: (None, []))
    monkeypatch.setattr(app, "_persist_faiss_index", lambda *args: None)
    folder = os.path.join(app.get_download_directory(), "zz-dup")

    def add(name, content=CONTENT):
        path = os.path.join("zz-dup", name)
        full = os.path.join(folder, name)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(content)
        app.tags[path] = ["Clip"]
        app.metadata_store[path] = {"duration": 5.0}
        return path

    add.full = lambda path: os.path.join(app.get_download_directory(), path)
    hashes = set(app.state_hashes)
    yield add
    for item in [i for i in app.trash_index["items"] if i["original_path"].startswith("zz-dup")]:
        app.permanently_delete_trash_item(item["trash_id"])
    for store in (app.tags, app.metadata_store, app.scores_store):
        for path in [p for p in store if p.startswith("zz-dup")]:
            store.pop(path)
    app.state_hashes.intersection_update(hashes)
    app.save_state()
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def during_scan(app_module, monkeypatch):
    """during_scan(action) runs the action once, when the scan is done and nothing is deleted yet."""
    def _set(action):
        scan, done = app_module.build_duplicate_report, []

        def report(*args, **kwargs):
            result = scan(*args, **kwargs)
            if not done:
                done.append(True)
                action()
            return result
        monkeypatch.setattr(app_module, "build_duplicate_report", report)
    return _set


async def test_the_server_answers_during_the_scan(client, make_user, headers, app_module, library, monkeypatch):
    admin = headers(make_user("Admin"))
    library("a.mp4"), library("b.mp4")
    scanning, go_on, file_hash = threading.Event(), threading.Event(), app_module.file_hash
    gave_up = []

    def slow_hash(path):
        scanning.set()
        if not go_on.wait(5):
            gave_up.append(path)  # nothing could answer until the scan went on
        return file_hash(path)
    monkeypatch.setattr(app_module, "file_hash", slow_hash)
    delete = asyncio.create_task(client.post("/api/admin/duplicates/delete-exact", json={}, headers=admin))
    try:
        assert await asyncio.to_thread(scanning.wait, 5)
        jobs = await (await client.get("/api/jobs", headers=admin)).json()
        assert gave_up == []
        assert "Delete all exact duplicates" in [job["title"] for job in jobs["jobs"]["active"]]
        job_id = await asyncio.wait_for(asyncio.to_thread(app_module.create_job, "zz", "zz synthetic"), 2)
        app_module.finish_job(job_id)
        assert gave_up == []
    finally:
        go_on.set()
        resp = await delete
    assert (await resp.json())["deleted"] == 1


def test_one_copy_of_each_group_stays(app_module, library):
    paths = [library(name) for name in ("a.mp4", "b.mp4", "c.mp4")]
    other = library("other.mp4", b"zz another one")
    result = app_module.delete_all_exact_duplicates()
    assert [p for p in paths if p in app_module.tags] == [paths[0]] == result["keepers"]
    assert result["deleted_paths"] == paths[1:] and result["deleted"] == 2 and result["skipped"] == []
    assert result["estimated_reclaimable_size"] == 2 * len(CONTENT)
    assert os.path.exists(library.full(paths[0])) and os.path.exists(library.full(other))
    assert not os.path.exists(library.full(paths[1]))
    assert sorted(i["original_path"] for i in app_module.trash_index["items"]
                  if i["original_path"].startswith("zz-dup")) == paths[1:]
    # Known again, so the same video isn't downloaded a second time.
    assert app_module.file_hash(library.full(paths[0])) in app_module.state_hashes


@pytest.mark.parametrize("change", ["kept copy trashed", "kept file gone", "kept file changed", "copy rescanned"])
def test_a_change_during_the_scan_deletes_nothing(app_module, library, during_scan, change):
    keep, copy = library("a.mp4"), library("b.mp4")

    def act():
        if change == "kept copy trashed":
            app_module.delete_indexed_file(keep)
        elif change == "kept file gone":
            os.remove(library.full(keep))
        elif change == "kept file changed":
            with open(library.full(keep), "ab") as f:
                f.write(b"more")
        else:
            app_module.metadata_store[copy]["sha256"] = "0" * 64
    during_scan(act)
    result = app_module.delete_all_exact_duplicates()
    assert result["deleted"] == 0 and result["skipped"] == [copy] and result["groups"] == []
    assert copy in app_module.tags and os.path.exists(library.full(copy))
    if change == "kept copy trashed":
        assert keep not in app_module.metadata_store  # the check leaves nothing behind


def test_one_file_listed_under_two_paths_stays(app_module, library):
    path = library("a.mp4")
    again = os.path.join("zz-dup", "..", "zz-dup", "a.mp4")
    app_module.tags[again] = ["Clip"]
    app_module.metadata_store[again] = {"duration": 5.0}
    result = app_module.delete_all_exact_duplicates()
    assert result["deleted"] == 0 and len(result["skipped"]) == 1
    assert os.path.exists(library.full(path))


def test_two_runs_do_not_overlap(app_module, library, monkeypatch):
    library("a.mp4"), library("b.mp4")
    scan, running, overlaps = app_module.build_duplicate_report, [], []

    def report(*args, **kwargs):
        overlaps.extend(running)
        running.append(True)
        threading.Event().wait(0.05)
        try:
            return scan(*args, **kwargs)
        finally:
            running.pop()
    monkeypatch.setattr(app_module, "build_duplicate_report", report)
    results = []
    threads = [threading.Thread(target=lambda: results.append(app_module.delete_all_exact_duplicates())) for _ in "12"]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(20)
    assert overlaps == [] and sorted(r["deleted"] for r in results) == [0, 1]
