"""Every setting changed through the API is still there after a restart.

"Restart" here is a new Python process that imports app.py on a copy of the test data folder, so
settings.json goes through the real startup code. Synthetic data only."""

import copy
import json
import os
import shutil
import subprocess
import sys
import zipfile
from urllib.parse import quote

import pytest

from telesaved import tag_studio as ts

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))

# conftest.py makes the data folder with mkdtemp and stubs the ML libraries, so hand it our copy.
RESTART = """
import json, sys, tempfile
make_temp_dir = tempfile.mkdtemp
tempfile.mkdtemp = lambda *args, **kwargs: sys.argv[1]
sys.path.insert(0, sys.argv[2])
import conftest
tempfile.mkdtemp = make_temp_dir
app = conftest._app
print("RESTARTED" + json.dumps({
    "settings": app.settings_data,
    "prompts": app.PROMPTS,
    "download_limit": app.sem.limit,
    "playback": app.playback_settings(),
    "learning": app._learning_payload(),
}))
"""


@pytest.fixture
def restart(app_module, tmp_path):
    """restart() -> what a new TeleSaved process has after loading the saved files.
    restart(edit) first lets edit(settings) change the copy of settings.json."""
    saved = copy.deepcopy(app_module.settings_data)
    limit = app_module.sem.limit
    count = 0

    def _restart(edit=None):
        nonlocal count
        count += 1
        base = tmp_path / f"restart{count}"
        shutil.copytree(app_module.BASE_PATH, base)
        if edit:
            settings_file = base / "settings.json"
            settings = json.loads(settings_file.read_text())
            edit(settings)
            settings_file.write_text(json.dumps(settings))
        env = {k: v for k, v in os.environ.items() if k != "TELESAVED_DOWNLOAD_CONCURRENCY"}
        done = subprocess.run([sys.executable, "-c", RESTART, str(base), TESTS_DIR],
                              capture_output=True, text=True, timeout=120, env=env)
        assert done.returncode == 0, done.stderr
        line = next(line for line in done.stdout.splitlines() if line.startswith("RESTARTED"))
        return json.loads(line[len("RESTARTED"):])

    yield _restart
    app_module._state.replace_learned_models({}, 0, "")
    app_module.settings_data.clear()
    app_module.settings_data.update(saved)
    app_module.refresh_tag_globals()
    app_module.sync_pipeline_tag_config()
    app_module._sources.set_download_concurrency(limit)
    app_module.save_settings()


@pytest.fixture
def send(client, make_user, headers):
    """send(path, json, method="post") -> the reply's JSON, as an administrator."""
    admin = headers(make_user("Admin"))

    async def _send(path, payload=None, method="post"):
        resp = await client.request(method, path, json=payload, headers=admin)
        body = await resp.json()
        assert resp.status == 200 and body.get("ok", True), body
        return body
    return _send


def _tunable_tag(app_module):
    return next(t for t in app_module.SYSTEM_TAGS if t in app_module.PROMPTS and t not in ts.DURATION_TAGS)


async def test_tag_prompts_survive_a_restart(app_module, send, restart):
    tag = _tunable_tag(app_module)
    url = f"/api/admin/tag-studio/tags/{quote(tag)}/prompts"
    await send(url, {"prompts": ["a synthetic phrase", "another one"]})
    after = restart()
    assert after["settings"]["tag_prompts"][tag] == ["a synthetic phrase", "another one"]
    assert after["prompts"][tag] == ["a synthetic phrase", "another one"]

    await send(url, method="delete")
    after = restart()
    assert tag not in after["settings"]["tag_prompts"]
    assert after["prompts"][tag] == app_module.DEFAULT_PROMPTS[tag]


async def test_playback_copies_survive_a_restart(send, restart):
    await send("/api/admin/playback", {"mode": "all", "encoder": "auto", "quality": 27})
    assert restart()["playback"] == {"mode": "all", "encoder": "auto", "quality": 27}


async def test_system_settings_survive_a_restart(app_module, send, restart, tmp_path):
    folder = str(tmp_path / "downloads")
    await send("/api/admin/system", {"auto_refresh": "60", "download_directory": folder, "download_concurrency": 7,
                                     "video_sources": ["me", "@synthetic_channel"]})
    after = restart()
    assert after["settings"]["download_concurrency"] == 7
    assert after["download_limit"] == 7
    assert after["settings"]["auto_refresh"] == "60"
    assert after["settings"]["download_directory"] == folder
    assert after["settings"]["video_sources"] == ["me", "@synthetic_channel"]


async def test_learning_survives_a_restart(send, restart):
    await send("/api/admin/tag-studio/learning/settings", {"bulk_weight": 0.52})
    before = await send("/api/admin/tag-studio/learning/retrain")
    assert before["model_version"] >= 1 and before["trained_at"]
    learning = restart()["learning"]
    for key in ("bulk_weight", "model_version", "trained_at"):
        assert learning[key] == before[key], key


async def test_a_lost_model_version_comes_back_from_the_stored_models(send, restart):
    """Up to 5.2.2 settings.json never had "learning", but the database kept the models."""
    await send("/api/admin/tag-studio/learning/retrain")
    before = await send("/api/admin/tag-studio/learning/retrain")
    assert before["model_version"] >= 2
    learning = restart(lambda settings: settings.pop("learning", None))["learning"]
    assert learning["model_version"] == before["model_version"]
    assert learning["trained_at"] == before["trained_at"]

    def newer(settings):
        settings["learning"] = {"model_version": 99, "trained_at": "2026-01-01T00:00:00"}
    assert restart(newer)["learning"]["model_version"] == 99


async def test_other_settings_survive_a_restart(app_module, send, restart):
    tag = _tunable_tag(app_module)
    await send("/api/admin/scoring", {"weights": {tag: 1.7}, "thresholds": {tag: 0.44}, "nudenet_threshold": 0.71})
    await send("/api/tags", {"tag": "Synthetic Tag"})
    await send("/api/tags/metadata", {"metadata": {"Synthetic Tag": {"label": "Synthetic label", "color": "#123456"}}})
    await send("/api/sources", {"profiles": [{"ref": "me", "notes": "synthetic note"}]})
    await send("/api/collections", {"name": "Synthetic collection", "q": "zz"})
    await send("/api/rules", {"name": "Synthetic rule", "conditions": {"path_contains": "zz"}})
    await send("/api/privacy/settings", {"enabled": False, "hide_filenames": True, "session_timeout_minutes": 42})
    settings = restart()["settings"]
    assert settings["tag_weights"][tag] == 1.7
    assert settings["tag_thresholds"][tag] == 0.44
    assert settings["nudenet_threshold"] == 0.71
    assert "Synthetic Tag" in settings["custom_tags"]
    assert settings["tag_metadata"]["Synthetic Tag"]["label"] == "Synthetic label"
    assert settings["source_profiles"]["me"]["notes"] == "synthetic note"
    assert "Synthetic collection" in [c["name"] for c in settings["smart_collections"]]
    assert "Synthetic rule" in [r["name"] for r in settings["automation_rules"]]
    assert settings["privacy"]["hide_filenames"] is True
    assert settings["privacy"]["session_timeout_minutes"] == 42


def test_a_setting_save_settings_does_not_know_is_saved_too(app_module, restart):
    app_module.settings_data["zz_future_setting"] = {"a": 1}
    app_module.save_settings()
    with open(app_module.SETTINGS_FILE) as f:
        on_disk = json.load(f)
    assert set(on_disk) == set(app_module.settings_data)
    assert restart()["settings"]["zz_future_setting"] == {"a": 1}


async def test_restoring_a_backup_brings_the_settings_back(app_module, send, restart, monkeypatch):
    tag = _tunable_tag(app_module)
    prompts_url = f"/api/admin/tag-studio/tags/{quote(tag)}/prompts"
    system = {"auto_refresh": "10", "download_directory": app_module.get_download_directory()}
    await send("/api/admin/system", {**system, "download_concurrency": 8})
    await send("/api/admin/playback", {"mode": "all", "quality": 27})
    await send(prompts_url, {"prompts": ["from the backup"]})
    await send("/api/admin/tag-studio/learning/settings", {"bulk_weight": 0.52})
    made = await send("/api/admin/backups", {})
    # Leave out the database: Windows can't replace telesaved.db while anything has it open.
    filename = "synthetic-settings.zip"
    made_path = os.path.join(app_module.BACKUP_PATH, (made.get("backup") or made)["filename"])
    with zipfile.ZipFile(made_path) as src, \
            zipfile.ZipFile(os.path.join(app_module.BACKUP_PATH, filename), "w") as dst:
        for name in src.namelist():
            if name != "telesaved.db":
                dst.writestr(name, src.read(name))

    await send("/api/admin/system", {**system, "download_concurrency": 2})
    await send("/api/admin/playback", {"mode": "off", "quality": 20})
    await send(prompts_url, {"prompts": ["changed since"]})
    await send("/api/admin/tag-studio/learning/settings", {"bulk_weight": 0.65})

    monkeypatch.setattr(app_module, "build_faiss_index", lambda: (None, []))
    monkeypatch.setattr(app_module, "_persist_faiss_index", lambda *args: None)
    await send("/api/admin/backups/restore", {"filename": filename})
    assert app_module.sem.limit == 8            # applied to downloads at once, not at the next restart
    after = restart()
    assert after["download_limit"] == 8
    assert after["playback"]["mode"] == "all" and after["playback"]["quality"] == 27
    assert after["prompts"][tag] == ["from the backup"]
    assert after["learning"]["bulk_weight"] == 0.52
