"""Review Studio player: audio-only playback of videos the browser can't decode.

Regression for "Review Studio, video comes up does not play video just audio". TeleSaved serves
originals and never transcodes, so an HEVC (H.265) phone recording plays its audio over a black box
in Firefox, and in Chrome without hardware HEVC support. The player now asks
GET /api/item/{path}/media for the codec and says why there is no picture.

Synthetic data only: the "video" is a few made-up bytes in the test temp dir, and ffprobe is faked.
"""

import json
import os
import re
from urllib.parse import quote

import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _ffprobe_json(video_codec="hevc", pix_fmt="yuv420p", audio_codec="aac", fmt="mov,mp4,m4a,3gp,3g2,mj2"):
    streams = []
    if video_codec:
        streams.append({"codec_type": "video", "codec_name": video_codec, "profile": "Main",
                        "width": 1920, "height": 1080, "pix_fmt": pix_fmt})
    if audio_codec:
        streams.append({"codec_type": "audio", "codec_name": audio_codec})
    return json.dumps({"streams": streams, "format": {"format_name": fmt}})


@pytest.fixture
def synthetic_video(app_module):
    """Write a tiny fake .mp4 under the download dir and index it; removed afterwards."""
    made = []

    def _make(rel_path, payload=b"\x00\x00\x00\x18ftypisom" + bytes(range(256)) * 8):
        abs_path = os.path.join(app_module.get_download_directory(), rel_path)
        os.makedirs(os.path.dirname(abs_path), exist_ok=True)
        with open(abs_path, "wb") as f:
            f.write(payload)
        app_module.tags[rel_path] = ["Clip"]
        made.append((rel_path, abs_path))
        return rel_path

    yield _make
    for rel_path, abs_path in made:
        app_module.tags.pop(rel_path, None)
        app_module.review_skip_map().pop(rel_path, None)
        try:
            os.remove(abs_path)
        except FileNotFoundError:
            pass
    app_module._media_info_cache.clear()


@pytest.fixture
def fake_ffprobe(app_module, monkeypatch):
    """fake_ffprobe(stdout) makes ffprobe print stdout; returns the list of commands run."""
    calls = []

    def _install(stdout, returncode=0):
        class _Result:
            pass

        def _run(cmd, *a, **k):
            calls.append(cmd)
            res = _Result()
            res.returncode, res.stdout, res.stderr = returncode, stdout, "boom" if returncode else ""
            return res

        monkeypatch.setattr(app_module.subprocess, "run", _run)
        return calls

    return _install


@pytest.mark.parametrize("codec,pix_fmt,expected", [
    ("h264", "yuv420p", "ok"),
    ("vp9", "yuv420p", "ok"),
    ("av1", "yuv420p", "ok"),
    ("hevc", "yuv420p", "limited"),
    ("hevc", "yuv420p10le", "limited"),
    ("h264", "yuv420p10le", "unsupported"),  # Hi10P: no browser decodes it
    ("vp9", "yuv420p10le", "limited"),
    ("mpeg4", "yuv420p", "unsupported"),
    ("wmv3", "", "unsupported"),
    ("", "", "none"),
])
def test_classify_browser_video_support(app_module, codec, pix_fmt, expected):
    assert app_module.classify_browser_video_support(codec, pix_fmt) == expected


async def test_media_info_names_hevc(client, make_user, headers, synthetic_video, fake_ffprobe):
    path = synthetic_video("zz-test/review player/phone clip #1.mp4")
    calls = fake_ffprobe(_ffprobe_json("hevc"))
    resp = await client.get(f"/api/item/{quote(path)}/media", headers=headers(make_user("Admin")))
    assert resp.status == 200, await resp.text()
    media = (await resp.json())["media"]
    assert media["video_codec"] == "hevc"
    assert media["video_codec_label"] == "HEVC (H.265)"
    assert media["browser_support"] == "limited"
    assert (media["width"], media["height"], media["audio_codec"]) == (1920, 1080, "aac")
    assert calls and calls[0][0] == "ffprobe"

    # Cached per file: a second open of the same video does not probe again.
    resp = await client.get(f"/api/item/{quote(path)}/media", headers=headers(make_user("Admin")))
    assert resp.status == 200
    assert len(calls) == 1


async def test_media_info_audio_only_file(client, make_user, headers, synthetic_video, fake_ffprobe):
    path = synthetic_video("zz-test/review player/voice note.mp4")
    fake_ffprobe(_ffprobe_json(video_codec=""))
    resp = await client.get(f"/api/item/{quote(path)}/media", headers=headers(make_user("Admin")))
    media = (await resp.json())["media"]
    assert media["video_codec"] == "" and media["browser_support"] == "none"


async def test_media_info_ignores_cover_art(client, make_user, headers, synthetic_video, fake_ffprobe):
    """An attached cover picture is a 'video' stream to ffprobe, but not a playable picture."""
    path = synthetic_video("zz-test/review player/cover art.mp4")
    probe = json.loads(_ffprobe_json(video_codec=""))
    probe["streams"].insert(0, {"codec_type": "video", "codec_name": "mjpeg", "width": 600, "height": 600})
    fake_ffprobe(json.dumps(probe))
    media = (await (await client.get(f"/api/item/{quote(path)}/media",
                                     headers=headers(make_user("Admin")))).json())["media"]
    assert media["browser_support"] == "none"


async def test_media_info_errors(client, make_user, headers, synthetic_video, fake_ffprobe, app_module):
    token = make_user("Admin")
    resp = await client.get(f"/api/item/{quote('zz-test/not indexed.mp4')}/media", headers=headers(token))
    assert resp.status == 404

    path = synthetic_video("zz-test/review player/gone.mp4")
    os.remove(os.path.join(app_module.get_download_directory(), path))
    assert (await client.get(f"/api/item/{quote(path)}/media", headers=headers(token))).status == 404

    path = synthetic_video("zz-test/review player/broken.mp4")
    fake_ffprobe("", returncode=1)
    resp = await client.get(f"/api/item/{quote(path)}/media", headers=headers(token))
    assert resp.status == 500
    assert "codec" in (await resp.json())["error"]


async def test_original_served_as_seekable_video(client, make_user, headers, synthetic_video):
    """The <video> gets the original with a video Content-Type and working byte ranges."""
    path = synthetic_video("zz-test/review player/range check.mp4")
    resp = await client.get(f"/files/{quote(path)}", headers={**headers(make_user("Admin")), "Range": "bytes=0-99"})
    assert resp.status == 206
    assert resp.headers["Content-Type"] == "video/mp4"
    assert len(await resp.read()) == 100


def test_review_studio_uses_codec_aware_player():
    with open(os.path.join(REPO_ROOT, "frontend", "src", "app.jsx"), encoding="utf-8") as f:
        html = f.read()
    studio = html[html.index("function AdminReviewStudio("):]
    studio = studio[:studio.index("\n  function ", 10)]
    assert "<ReviewPlayer" in studio
    assert "<video" not in studio, "Review Studio must play through ReviewPlayer"

    player = html[html.index("function ReviewPlayer("):html.index("function AdminReviewStudio(")]
    assert "/media`" in player
    # Detects a missing picture: no video track, no decoded frames, or an unsupported source.
    assert re.search(r"videoWidth\s*===\s*0", player)
    assert "totalVideoFrames" in player
    assert "error.code === 4" in player
    assert "can't decode this video's codec" in player
    # Plays the browser-playable copy when there is one, and can ask for one.
    assert 'playback.status === "ready"' in player and "src={src}" in player
    assert "/playback-copy`" in player


def test_library_players_prefer_the_playback_copy():
    with open(os.path.join(REPO_ROOT, "frontend", "src", "app.jsx"), encoding="utf-8") as f:
        html = f.read()
    plays = re.findall(r'href=\{`?\$?\{?item\.(?:playback_url \|\| item\.)?file_url', html)
    assert plays, "no ▶ links found"
    bare = re.findall(r'href=\{item\.file_url\} target="_blank"', html)
    assert not bare, "▶ links must open item.playback_url || item.file_url"
