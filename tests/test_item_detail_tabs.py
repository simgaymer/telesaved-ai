"""Video info page tabs (ItemDetailPage in frontend/src/app.jsx): the payload shapes each tab reads.

Regression: the Scenes tab read `scene_timeline` as an array and `frame_urls` as strings, so every
thumbnail was `src="[object Object]"`; the Audio tab checked statuses the backend never sends
("none"/"done"/"error") and rendered nothing. All data here is synthetic.
"""

import os
import shutil
from urllib.parse import quote

import pytest
from conftest import remove_served_file

# What the frontend's Audio tab switches on. Keep in step with telesaved/audio.py.
AUDIO_STATUSES = {"not_analyzed", "complete", "failed", "missing_file", "analyzing"}
TRANSCRIPT_STATUSES = {"not_requested", "complete", "no_audio", "failed", "unavailable"}


@pytest.fixture
async def indexed(app_module):
    added, dirs = [], []

    def _add(rel_path, meta=None, scores=None):
        app_module.tags[rel_path] = ["Clip"]
        app_module.metadata_store[rel_path] = dict(meta or {})
        if scores is not None:
            app_module.scores_store[rel_path] = dict(scores)
        added.append(rel_path)
        return rel_path

    _add.dirs = dirs
    yield _add
    for rel_path in added:
        app_module.tags.pop(rel_path, None)
        app_module.metadata_store.pop(rel_path, None)
        app_module.scores_store.pop(rel_path, None)
    for path in dirs:
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        else:
            await remove_served_file(path)


async def _detail(client, headers, token, path):
    resp = await client.get(f"/api/item/{quote(path)}", headers=headers(token))
    assert resp.status == 200, await resp.text()
    return await resp.json()


async def test_tags_tab_gets_scores(client, make_user, headers, indexed):
    path = indexed("zz-test/tags tab.mp4", scores={"Clip": 0.91, "Movie": 0.12})
    body = await _detail(client, headers, make_user("Admin"), path)
    assert body["score_map"] == {"Clip": 0.91, "Movie": 0.12}
    assert [r["tag"] for r in body["score_rows"]] == ["Clip", "Movie"]
    assert body["score_rows"][0]["score_percent"] == 91.0
    assert "Clip" in body["tags"]


async def test_scenes_tab_shape_and_thumbnails_resolve(client, make_user, headers, indexed, app_module):
    path = "zz-test/scenes tab #1.mp4"
    thumb_url = app_module.scene_url_for_file(path, 1)
    thumb_abs = app_module.scene_abs_path_for_file(path, 1)
    os.makedirs(os.path.dirname(thumb_abs), exist_ok=True)
    with open(thumb_abs, "wb") as f:
        f.write(b"\xff\xd8synthetic-jpeg")
    indexed.dirs.append(thumb_abs)
    indexed(path, meta={"scene_timeline": {"scene_count": 1, "scenes": [
        {"index": 1, "time": 0.0, "time_human": "0:00", "duration_human": "0:05", "title": "Opening",
         "thumbnail_url": thumb_url}]}})
    token = make_user("Admin")
    body = await _detail(client, headers, token, path)

    timeline = body["scene_timeline"]
    assert isinstance(timeline, dict) and isinstance(timeline["scenes"], list)
    scene = timeline["scenes"][0]
    for key in ("index", "time", "time_human", "title", "thumbnail_url"):
        assert key in scene
    resp = await client.get(scene["thumbnail_url"], headers=headers(token))
    assert resp.status == 200
    assert await resp.read() == b"\xff\xd8synthetic-jpeg"


async def test_frame_urls_are_objects_with_a_working_url(client, make_user, headers, indexed, app_module):
    path = indexed("zz-test/frames-tab.mp4")
    folder = os.path.join(app_module.FRAME_PATH, os.path.basename(path))
    os.makedirs(folder, exist_ok=True)
    indexed.dirs.append(folder)
    with open(os.path.join(folder, "frame_0001.jpg"), "wb") as f:
        f.write(b"\xff\xd8frame")
    token = make_user("Admin")
    frames = (await _detail(client, headers, token, path))["frame_urls"]
    assert frames and isinstance(frames[0], dict) and frames[0]["url"].startswith("/frame-preview/")
    resp = await client.get(frames[0]["url"], headers=headers(token))
    assert resp.status == 200


async def test_audio_tab_statuses_are_ones_the_frontend_handles(client, make_user, headers, indexed):
    token = make_user("Admin")
    fresh = indexed("zz-test/audio-none.mp4")
    audio = (await _detail(client, headers, token, fresh))["audio"]
    assert audio["status"] in AUDIO_STATUSES and audio["transcript_status"] in TRANSCRIPT_STATUSES
    assert audio["status"] == "not_analyzed"

    done = indexed("zz-test/audio-done.mp4", meta={"audio": {
        "status": "complete", "has_audio": True, "transcript_status": "complete",
        "transcript_segments": [{"start": 0.0, "end": 2.5, "text": "synthetic line one"},
                                {"start": 3.0, "end": 4.0, "text": "synthetic line two"}]}})
    audio = (await _detail(client, headers, token, done))["audio"]
    assert audio["status"] == "complete" and audio["transcript_status"] == "complete"
    seg = audio["transcript_segments"][0]
    for key in ("timestamp", "speaker", "text"):
        assert key in seg
    assert audio["transcript_script"]


async def test_scene_detection_checks_source_access(client, make_user, headers, indexed, app_module, monkeypatch):
    """POST /scenes needs content.manage AND access to the video's source (it had only the former)."""
    path = indexed("srcB/zz-scenes-secret.mp4", meta={"source_ref": "srcB"})
    app_module.auth_data["groups"]["Users"]["permissions"] = list(
        app_module.auth_data["groups"]["Users"]["permissions"]) + ["content.manage"]
    token = make_user("Users", username="editor")
    app_module.auth_data["source_access"]["users"]["editor"] = ["srcA"]
    calls = []
    monkeypatch.setattr(app_module, "build_scene_timeline", lambda *a, **k: calls.append(a) or {"scenes": []})

    resp = await client.post(f"/api/item/{quote(path)}/scenes", json={}, headers=headers(token))
    assert resp.status == 403
    assert calls == []
