"""Browser playback copies (telesaved/playback.py and its wiring in app.py).

Videos whose codec browsers can't always decode (HEVC from phones, mostly) get an H.264 copy that
every player uses, while the original stays untouched.

Synthetic data only: "videos" are a few made-up bytes in the test temp dir. ffprobe and ffmpeg are
faked. The fake ffmpeg writes placeholder bytes where the real one would write the MP4.
"""

import json
import os
from urllib.parse import quote

import pytest

import telesaved.playback as pb


# â”€â”€ Pure helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def test_normalize_settings_defaults_and_bad_values():
    assert pb.normalize_settings(None) == {"mode": "incompatible", "encoder": "auto", "quality": 23}
    assert pb.normalize_settings({"mode": "nope", "encoder": "x265", "quality": "abc"}) == pb.DEFAULT_SETTINGS
    assert pb.normalize_settings({"mode": "ALL", "encoder": "h264_vaapi", "quality": 99})["quality"] == pb.QUALITY_MAX
    assert pb.normalize_settings({"mode": "off", "quality": 1}) == {"mode": "off", "encoder": "auto", "quality": pb.QUALITY_MIN}


@pytest.mark.parametrize("mode,support,expected", [
    ("off", "unsupported", False), ("off", "limited", False),
    ("incompatible", "ok", False), ("incompatible", "limited", True), ("incompatible", "unsupported", True),
    ("all", "ok", True), ("all", "none", False), ("incompatible", "none", False),
])
def test_needs_copy(mode, support, expected):
    assert pb.needs_copy(mode, support) is expected


@pytest.mark.parametrize("encoder,marker", [
    ("libx264", ["-crf", "23"]), ("h264_nvenc", ["-cq", "23"]),
    ("h264_qsv", ["-init_hw_device", "qsv=hw"]), ("h264_vaapi", ["-vaapi_device", "/dev/dri/renderD128"]),
])
def test_ffmpeg_command(encoder, marker):
    cmd = pb.build_ffmpeg_command("/in/clip.mov", "/out/x.mp4.part", encoder, 23)
    assert cmd[0] == "ffmpeg" and cmd[-1] == "/out/x.mp4.part"
    assert cmd[cmd.index("-c:v") + 1] == encoder
    assert cmd[cmd.index("-i") + 1] == "/in/clip.mov"
    assert "+faststart" in cmd and "aac" in cmd
    assert "0:a:0?" in cmd, "a video without audio must still encode"
    assert any(marker == cmd[i:i + 2] for i in range(len(cmd) - 1))
    vf = cmd[cmd.index("-vf") + 1]
    assert vf.startswith("scale=") and "1920" in vf


def test_resolve_encoder():
    assert pb.resolve_encoder("auto", {"libx264": True}) == "libx264"
    assert pb.resolve_encoder("auto", {"libx264": True, "h264_qsv": True, "h264_vaapi": True}) == "h264_qsv"
    assert pb.resolve_encoder("auto", {"h264_nvenc": True, "h264_vaapi": True}) == "h264_nvenc"
    assert pb.resolve_encoder("libx264", {"h264_nvenc": True}) == "libx264"


def test_encoder_env_unhides_gpu_for_nvenc_only(monkeypatch):
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "")
    assert "CUDA_VISIBLE_DEVICES" not in pb.encoder_env("h264_nvenc")
    assert pb.encoder_env("libx264")["CUDA_VISIBLE_DEVICES"] == ""


def test_copy_name_is_short_and_safe():
    name = pb.copy_name("../" + "very long folder/" * 40 + "clip #1?.mp4")
    assert name.endswith(".mp4") and len(name) < 64 and "/" not in name and ".." not in name
    assert name != pb.copy_name("other.mp4")


def test_copy_is_fresh(tmp_path):
    src, copy = tmp_path / "src.mp4", tmp_path / "copy.mp4"
    src.write_bytes(b"x")
    assert not pb.copy_is_fresh(str(copy), str(src))
    copy.write_bytes(b"y")
    os.utime(copy, (1000, 1000))
    assert not pb.copy_is_fresh(str(copy), str(src)), "an original changed after the copy needs a new copy"
    os.utime(copy, None)
    os.utime(src, (1000, 1000))
    assert pb.copy_is_fresh(str(copy), str(src))
    copy.write_bytes(b"")
    assert not pb.copy_is_fresh(str(copy), str(src))


class _Result:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode, self.stdout, self.stderr = returncode, stdout, stderr


def _strip_nice(cmd):
    return list(cmd[3:]) if cmd and cmd[0] == "nice" else list(cmd)


def test_make_copy_falls_back_to_cpu_and_is_atomic(tmp_path, monkeypatch):
    src = tmp_path / "in.mov"
    src.write_bytes(b"original")
    out = tmp_path / "copies" / "x.mp4"
    tried = []

    def fake_run(cmd, *a, **k):
        cmd = _strip_nice(cmd)
        encoder = cmd[cmd.index("-c:v") + 1]
        tried.append(encoder)
        if encoder == "h264_vaapi":
            return _Result(1, stderr="Failed to initialise VAAPI connection")
        with open(cmd[-1], "wb") as f:
            f.write(b"fake mp4")
        return _Result(0)

    monkeypatch.setattr(pb.subprocess, "run", fake_run)
    result = pb.make_copy(str(src), str(out), "h264_vaapi", 23)
    assert tried == ["h264_vaapi", "libx264"]
    assert result["encoder"] == "libx264" and out.read_bytes() == b"fake mp4"
    assert not (tmp_path / "copies" / "x.mp4.part").exists()


def test_make_copy_failure_leaves_nothing(tmp_path, monkeypatch):
    src = tmp_path / "in.mov"
    src.write_bytes(b"original")
    out = tmp_path / "x.mp4"

    def fake_run(cmd, *a, **k):
        with open(_strip_nice(cmd)[-1], "wb") as f:
            f.write(b"half")
        return _Result(1, stderr="Invalid data found when processing input")

    monkeypatch.setattr(pb.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="Invalid data"):
        pb.make_copy(str(src), str(out), "libx264", 23)
    assert os.listdir(tmp_path) == ["in.mov"]


def test_remove_orphans_keeps_indexed_and_in_progress(tmp_path):
    keep, part, orphan = pb.copy_name("a.mp4"), pb.copy_name("b.mp4") + ".part", pb.copy_name("gone.mp4")
    for name in (keep, part, orphan, orphan + ".part", "README.txt"):
        (tmp_path / name).write_bytes(b"x")
    assert pb.remove_orphans(str(tmp_path), ["a.mp4", "b.mp4"]) == 2
    assert sorted(os.listdir(tmp_path)) == sorted([keep, part, "README.txt"])
    assert pb.cache_usage(str(tmp_path)) == {"copies": 1, "bytes": 1}


# â”€â”€ App wiring â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def _probe(codec, pix_fmt="yuv420p"):
    streams = [{"codec_type": "audio", "codec_name": "aac"}]
    if codec:
        streams.insert(0, {"codec_type": "video", "codec_name": codec, "width": 1080, "height": 1920, "pix_fmt": pix_fmt})
    return json.dumps({"streams": streams, "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2"}})


@pytest.fixture
def media_env(app_module, monkeypatch):
    """Synthetic videos plus fake ffprobe/ffmpeg. env.add(rel_path, codec) indexes one."""
    codecs = {}
    encodes = []
    made = []

    def fake_run(cmd, *a, **k):
        cmd = _strip_nice(cmd)
        if cmd[0] == "ffprobe":
            return _Result(0, _probe(codecs.get(os.path.basename(cmd[-1]), "h264")))
        if cmd[0] == "ffmpeg":
            encodes.append(cmd)
            with open(cmd[-1], "wb") as f:
                f.write(b"\x00\x00\x00\x18ftypisom playback copy")
            return _Result(0)
        raise AssertionError(f"unexpected command {cmd}")

    monkeypatch.setattr(app_module.subprocess, "run", fake_run)
    monkeypatch.setattr(pb, "detect_encoders", lambda *a, **k: {"libx264": True, "h264_nvenc": False,
                                                                "h264_qsv": False, "h264_vaapi": False})
    saved_settings = app_module.settings_data.get("playback_copies")

    class Env:
        encoded = encodes

        @staticmethod
        def add(rel_path, codec="hevc"):
            abs_path = os.path.join(app_module.get_download_directory(), rel_path)
            os.makedirs(os.path.dirname(abs_path), exist_ok=True)
            with open(abs_path, "wb") as f:
                f.write(b"synthetic original " + rel_path.encode())
            codecs[os.path.basename(abs_path)] = codec
            app_module.tags[rel_path] = ["Clip"]
            made.append(rel_path)
            return rel_path

        @staticmethod
        def settings(**values):
            app_module.settings_data["playback_copies"] = pb.normalize_settings(values)

    yield Env
    for rel_path in made:
        app_module.tags.pop(rel_path, None)
        app_module.metadata_store.pop(rel_path, None)
        app_module.remove_playback_copy(rel_path)
        try:
            os.remove(os.path.join(app_module.get_download_directory(), rel_path))
        except FileNotFoundError:
            pass
    if saved_settings is None:
        app_module.settings_data.pop("playback_copies", None)
    else:
        app_module.settings_data["playback_copies"] = saved_settings
    app_module._media_info_cache.clear()
    app_module._playback_pending.clear()
    app_module._playback_queued.clear()
    app_module._playback_failures.clear()


def test_hevc_gets_a_copy_h264_does_not(app_module, media_env):
    hevc = media_env.add("zz-test/playback/phone #1.mov", "hevc")
    h264 = media_env.add("zz-test/playback/fine.mp4", "h264")
    assert app_module.ensure_playback_copy(hevc) == "made"
    assert app_module.ensure_playback_copy(h264) == "skipped"
    assert app_module.ensure_playback_copy(hevc) == "ready"
    assert len(media_env.encoded) == 1
    assert os.path.exists(app_module.playback_copy_abs(hevc))
    assert not os.path.exists(app_module.playback_copy_abs(h264))
    assert app_module.playback_url_for_path(hevc) == "/playback/" + quote(hevc)
    assert app_module.playback_url_for_path(h264) == ""


def test_modes_and_force(app_module, media_env):
    h264 = media_env.add("zz-test/playback/mode.mp4", "h264")
    media_env.settings(mode="off")
    assert app_module.ensure_playback_copy(h264) == "skipped"
    assert app_module.queue_playback_copy(h264) is False
    assert app_module.ensure_playback_copy(h264, force=True) == "made"
    audio_only = media_env.add("zz-test/playback/voice.m4a", "")
    assert app_module.ensure_playback_copy(audio_only, force=True) == "skipped"
    media_env.settings(mode="all")
    other = media_env.add("zz-test/playback/all.mp4", "h264")
    assert app_module.ensure_playback_copy(other) == "made"


async def test_player_uses_the_copy(client, make_user, headers, app_module, media_env):
    token = make_user("Admin")
    path = media_env.add("zz-test/playback/review.mov", "hevc")
    body = await (await client.get(f"/api/item/{quote(path)}/media", headers=headers(token))).json()
    assert body["playback"]["status"] == "none" and body["playback"]["mode"] == "incompatible"
    assert (await client.get(f"/playback/{quote(path)}", headers=headers(token))).status == 404

    app_module.ensure_playback_copy(path)
    body = await (await client.get(f"/api/item/{quote(path)}/media", headers=headers(token))).json()
    assert body["playback"] == {"status": "ready", "url": "/playback/" + quote(path), "error": "", "mode": "incompatible"}
    resp = await client.get(f"/playback/{quote(path)}", headers={**headers(token), "Range": "bytes=0-7"})
    assert resp.status == 206 and resp.headers["Content-Type"] == "video/mp4"
    assert await resp.read() == b"\x00\x00\x00\x18ftyp"
    item = await (await client.get(f"/api/item/{quote(path)}", headers=headers(token))).json()
    item = item.get("item", item)
    assert item["playback_url"] == "/playback/" + quote(path)
    assert item["file_url"] == "/files/" + quote(path), "downloads stay on the original"


async def test_playback_route_needs_login(client, make_user, app_module, media_env):
    make_user("Admin")   # auth initialised, so anonymous requests are refused
    path = media_env.add("zz-test/playback/anon.mov", "hevc")
    app_module.ensure_playback_copy(path)
    assert (await client.get(f"/playback/{quote(path)}")).status == 401


async def test_request_copy_from_player(client, make_user, headers, app_module, media_env):
    path = media_env.add("zz-test/playback/ask.mp4", "h264")
    viewer = make_user("Viewer")
    assert (await client.post(f"/api/item/{quote(path)}/playback-copy", headers=headers(viewer))).status == 403
    resp = await client.post(f"/api/item/{quote(path)}/playback-copy", headers=headers(make_user("Admin")))
    assert resp.status == 200, await resp.text()
    assert (await resp.json())["playback"]["status"] == "queued"
    assert list(app_module._playback_pending) == [(path, True)]
    resp = await client.post(f"/api/item/{quote('zz-test/not indexed.mp4')}/playback-copy",
                             headers=headers(make_user("Admin")))
    assert resp.status == 404


async def test_worker_makes_queued_copy(app_module, media_env, monkeypatch):
    path = media_env.add("zz-test/playback/queued.mov", "hevc")
    assert app_module.queue_playback_copy(path) is True
    assert app_module.queue_playback_copy(path) is True   # no duplicate
    assert len(app_module._playback_pending) == 1
    sleeps = []

    async def stop_when_idle(_seconds):
        sleeps.append(_seconds)
        raise StopAsyncIteration

    monkeypatch.setattr(app_module.asyncio, "sleep", stop_when_idle)
    with pytest.raises(StopAsyncIteration):
        await app_module.playback_copy_worker()
    assert app_module.playback_state(path)["status"] == "ready"
    assert not app_module._playback_queued


async def test_admin_settings(client, make_user, headers, app_module, media_env):
    token = make_user("Admin")
    body = await (await client.get("/api/admin/playback", headers=headers(token))).json()
    assert body["settings"] == pb.DEFAULT_SETTINGS and body["encoder_in_use"] == "libx264"
    assert body["usage"]["human"]

    bad = await client.post("/api/admin/playback", json={"mode": "sometimes"}, headers=headers(token))
    assert bad.status == 400
    gpu = await client.post("/api/admin/playback", json={"encoder": "h264_nvenc"}, headers=headers(token))
    assert gpu.status == 400 and "doesn't work" in (await gpu.json())["error"]

    ok = await client.post("/api/admin/playback", json={"mode": "all", "quality": 20}, headers=headers(token))
    assert ok.status == 200, await ok.text()
    assert app_module.settings_data["playback_copies"] == {"mode": "all", "encoder": "auto", "quality": 20}
    viewer = make_user("Viewer")
    assert (await client.get("/api/admin/playback", headers=headers(viewer))).status == 403


async def test_backfill_job(app_module, media_env):
    hevc = media_env.add("zz-test/playback/backfill-a.mov", "hevc")
    media_env.add("zz-test/playback/backfill-b.mp4", "h264")
    orphan = os.path.join(app_module.PLAYBACK_PATH, pb.copy_name("zz-test/playback/deleted long ago.mp4"))
    with open(orphan, "wb") as f:
        f.write(b"old")
    job = app_module.enqueue_system_job("playback_copies")
    app_module.queued_job_ids.remove(job["id"])   # run it here, not in the worker loop
    await app_module.run_queued_system_job(job["id"])
    done = app_module.get_job(job["id"])
    assert done["status"] == "complete", done
    result = done["metadata"]["result"]
    assert result["made"] >= 1 and result["failed"] == 0 and result["orphans_removed"] >= 1
    assert os.path.exists(app_module.playback_copy_abs(hevc))
    assert not os.path.exists(orphan)


def test_rename_moves_copy_and_trash_removes_it(app_module, media_env):
    path = media_env.add("zz-test/playback/before.mov", "hevc")
    app_module.ensure_playback_copy(path)
    renamed = app_module.rename_indexed_file(path, "after.mov")["new_path"]
    try:
        assert not os.path.exists(app_module.playback_copy_abs(path))
        assert app_module.playback_copy_ready(renamed)

        trashed = app_module.soft_delete_indexed_file(renamed)
        assert not os.path.exists(app_module.playback_copy_abs(renamed))
        app_module.restore_trash_item(trashed["trash_id"])
        assert renamed in app_module.tags
        assert (renamed, False) in app_module._playback_pending, "a restored video gets its copy back"
    finally:
        app_module.tags.pop(renamed, None)
        app_module.metadata_store.pop(renamed, None)
        app_module.remove_playback_copy(renamed)
        try:
            os.remove(os.path.join(app_module.get_download_directory(), renamed))
        except FileNotFoundError:
            pass


def test_ingest_queues_a_copy(app_module):
    """telesaved/sources.py calls this hook after indexing each downloaded video."""
    import telesaved.sources as sources
    assert "queue_playback_copy" in sources._cfg
    src = open(sources.__file__, encoding="utf-8").read()
    assert '_cfg.get("queue_playback_copy"' in src
