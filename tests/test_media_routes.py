"""Media routes serve library videos and the files made from them, and nothing else.

Synthetic files only, in the throwaway folder conftest.py sets up.
"""

import os
from urllib.parse import quote

import pytest
from conftest import remove_served_file

OWN_FILES = ["auth.json", "telesaved.db", "settings.json", "state.json", "telesaved.log", "zz-planted.key"]
KINDS = ["files", "playback", "thumbs", "previews", "scenes", "frame-preview"]


@pytest.fixture
async def lib(app_module, monkeypatch):
    """lib.add(rel_path, source_ref) indexes a video and creates every file the media routes serve for it."""
    app = app_module
    made, indexed = [], []

    class Lib:
        def write(self, abs_path, data=b"synthetic"):
            os.makedirs(os.path.dirname(abs_path), exist_ok=True)
            if not os.path.exists(abs_path):
                with open(abs_path, "wb") as f:
                    f.write(data)
                made.append(abs_path)
            return abs_path

        def add(self, rel_path, source_ref=None, index=True):
            self.write(os.path.join(app.get_download_directory(), rel_path))
            self.write(app.thumb_abs_path_for_file(rel_path))
            self.write(app.preview_abs_path_for_file(rel_path))
            self.write(app.scene_abs_path_for_file(rel_path, 1))
            self.write(app.playback_copy_abs(rel_path))
            self.write(os.path.join(app.FRAME_PATH, os.path.basename(rel_path), "frame_001.jpg"))
            if index:
                app.tags[rel_path] = ["Clip"]
                app.metadata_store[rel_path] = {"source_ref": source_ref} if source_ref else {}
                indexed.append(rel_path)
            return rel_path

        def urls(self, rel_path):
            return {
                "files": f"/files/{quote(rel_path)}",
                "playback": f"/playback/{quote(rel_path)}",
                "thumbs": f"/thumbs/{quote(app.thumb_rel_path_for_file(rel_path))}",
                "previews": f"/previews/{quote(app.preview_rel_path_for_file(rel_path))}",
                "scenes": app.scene_url_for_file(rel_path, 1),
                "frame-preview": f"/frame-preview/{quote(os.path.basename(rel_path))}/frame_001.jpg",
            }

    monkeypatch.setattr(app, "playback_copy_ready", lambda rel, source_abs=None: os.path.exists(app.playback_copy_abs(rel)))
    yield Lib()
    for rel_path in indexed:
        app.tags.pop(rel_path, None)
        app.metadata_store.pop(rel_path, None)
    for abs_path in made:
        await remove_served_file(abs_path)


@pytest.fixture
def viewer(app_module, make_user, headers):
    """viewer(grants) -> request headers for an ordinary user with exactly those source grants."""
    token = make_user("Users", username="zzviewer")

    def _viewer(grants):
        app_module.auth_data["source_access"]["users"]["zzviewer"] = list(grants)
        return headers(token)
    return _viewer


async def _statuses(client, urls, hdrs):
    return {kind: (await client.get(url, headers=hdrs)).status for kind, url in urls.items()}


@pytest.mark.parametrize("grants", [[], ["@zzother"], ["me"], ["*"]])
@pytest.mark.parametrize("prefix", ["/files/", "/playback/"])
async def test_own_files_are_never_served(client, viewer, lib, app_module, grants, prefix):
    hdrs = viewer(grants)
    for name in OWN_FILES:
        lib.write(os.path.join(app_module.BASE_PATH, name))
        for url in (name, "./" + name, "x/../" + name, "%2e%2f" + name, "%2F" + name):
            resp = await client.get(prefix + url, headers=hdrs)
            assert resp.status == 404, (grants, prefix + url)
        assert await (await client.get(prefix + name, headers=hdrs)).text() == "Not found"


@pytest.mark.parametrize("group", ["Admin", "Manager"])
async def test_own_files_are_not_served_to_privileged_users_either(client, make_user, headers, lib, app_module, group):
    hdrs = headers(make_user(group))
    for name in OWN_FILES:
        lib.write(os.path.join(app_module.BASE_PATH, name))
        assert (await client.get("/files/" + name, headers=hdrs)).status == 404, name
    absolute = quote(os.path.join(app_module.BASE_PATH, "auth.json"), safe="")
    assert (await client.get("/files/" + absolute, headers=hdrs)).status == 404


@pytest.mark.parametrize("grants, allowed", [([], False), (["@zzother"], False), (["me"], False), (["@zzsrc"], True), (["*"], True)])
async def test_library_media_follows_the_source_grant(client, viewer, lib, grants, allowed):
    path = lib.add("zz-media/granted clip #1.mp4", "@zzsrc")
    expected = 200 if allowed else 404
    assert await _statuses(client, lib.urls(path), viewer(grants)) == dict.fromkeys(KINDS, expected)


@pytest.mark.parametrize("grants", [["me"], ["*"]])
async def test_files_on_disk_but_not_in_the_library_are_refused(client, viewer, lib, grants):
    path = lib.add("zz-media/leftover.mp4", index=False)
    assert await _statuses(client, lib.urls(path), viewer(grants)) == dict.fromkeys(KINDS, 404)


async def test_videos_from_early_versions_still_play_for_saved_messages(client, viewer, lib):
    path = lib.add("zz-media/no-source.mp4")
    assert await _statuses(client, lib.urls(path), viewer(["me"])) == dict.fromkeys(KINDS, 200)


@pytest.mark.parametrize("path", ["zz__double__under.mp4", "zz-media/a__b.mp4", "zz-media/___x___.mp4", "zz-media/clip__scene_001.jpg.mp4"])
async def test_double_underscores_in_a_title_keep_their_images(client, viewer, lib, path):
    lib.add(path, "@zzsrc")
    assert await _statuses(client, lib.urls(path), viewer(["@zzsrc"])) == dict.fromkeys(KINDS, 200)
    assert await _statuses(client, lib.urls(path), viewer(["me"])) == dict.fromkeys(KINDS, 404)


async def test_images_two_videos_could_own_need_access_to_both(client, viewer, lib):
    mine = lib.add(os.path.join("zz", "same.mp4"), "@zzsrc")
    theirs = lib.add("zz__same.mp4", "@zzprivate")
    urls = lib.urls(mine)
    assert urls["thumbs"] == lib.urls(theirs)["thumbs"], "the two names collide"
    got = await _statuses(client, urls, viewer(["@zzsrc"]))
    assert (got["files"], got["thumbs"], got["previews"], got["scenes"]) == (200, 404, 404, 404)
    assert set((await _statuses(client, urls, viewer(["@zzsrc", "@zzprivate"]))).values()) == {200}


async def test_frames_shared_by_two_videos_need_access_to_both(client, viewer, lib):
    mine = lib.add("zz-a/IMG_0001.mp4", "@zzsrc")
    lib.add("zz-b/IMG_0001.mp4", "@zzprivate")
    url = lib.urls(mine)["frame-preview"]
    assert (await client.get(url, headers=viewer(["@zzsrc"]))).status == 404
    assert (await client.get(url, headers=viewer(["@zzsrc", "@zzprivate"]))).status == 200


async def test_the_lookup_follows_renames_and_deletes(client, viewer, lib, app_module):
    old = lib.add("zz-media/before.mp4", "@zzsrc")
    new = lib.add("zz-media/after.mp4", "@zzsrc", index=False)
    hdrs = viewer(["@zzsrc"])
    assert (await client.get(lib.urls(old)["thumbs"], headers=hdrs)).status == 200
    # A rename swaps one path for another, so the library stays the same size.
    app_module.tags[new] = app_module.tags.pop(old)
    app_module.metadata_store[new] = app_module.metadata_store.pop(old)
    try:
        assert (await client.get(lib.urls(old)["thumbs"], headers=hdrs)).status == 404
        assert (await client.get(lib.urls(new)["thumbs"], headers=hdrs)).status == 200
    finally:
        app_module.tags.pop(new, None)
        app_module.metadata_store.pop(new, None)


async def test_images_only_come_from_their_own_folder(client, viewer, lib):
    path = lib.add("zz-media/shape.mp4", "@zzsrc")
    hdrs = viewer(["*"])
    thumb = lib.urls(path)["thumbs"]
    for url in (thumb[:-4] + ".gif", thumb[:-4], thumb + ".jpg", "/thumbs/", "/scenes/x.jpg", "/thumbs/..%2Fauth.json",
                lib.urls(path)["frame-preview"].replace("frame_001.jpg", "..%5C..%5Cauth.json")):
        assert (await client.get(url, headers=hdrs)).status == 404, url
