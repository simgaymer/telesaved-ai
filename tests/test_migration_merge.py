"""telesaved-migrate import --merge: combining a bundle with a library that already has videos.

Synthetic data only: two made-up servers in temp folders, with made-up videos, users and
Telegram ids.
"""

import json
import os
import sqlite3

import pytest

import telesaved.migration as mig
import telesaved.migration_merge as mm
from test_migration import CHANNEL, SOURCE_ACCOUNT, _add_video, _make_server, _rows  # noqa: F401
from test_migration import schema, source, target  # noqa: F401  (fixtures)

TARGET_ACCOUNT = "222222"
QUIET = {"log": lambda *a: None}


def _db(path):
    return mig._connect(path)


@pytest.fixture
def busy_target(tmp_path, schema):  # noqa: F811
    """A running library: its own videos, a duplicate of an incoming video, and a path clash."""
    server = _make_server(tmp_path, "busy", schema, base_rel="srv/telesaved", download_rel="library")
    _add_video(server, "2026-01-02/saved.mp4", content=b"a different video at the same path",
               meta={"source_ref": "me", "message_id": 5, "message_key": f"{TARGET_ACCOUNT}:5"},
               labels=[("Outdoor", "user_confirmed")])
    # Same bytes as the incoming channel video, at another path, with less known about it.
    _add_video(server, "mine/copy.mp4", content=b"channel-video",
               meta={"source_ref": CHANNEL, "message_id": 42, "message_key": f"{CHANNEL}:42"},
               labels=[("Outdoor", "ai_inferred")])
    with _db(server.db_file) as conn:
        conn.execute("INSERT OR REPLACE INTO app_meta(key, value) VALUES ('telegram_account_id', ?)", (TARGET_ACCOUNT,))
        conn.executemany("INSERT INTO message_ids(message_id, value_json) VALUES (?, ?)",
                         [(k, json.dumps(k)) for k in (f"{TARGET_ACCOUNT}:5", f"{CHANNEL}:42")])
        conn.execute("INSERT INTO learned_tag_models(tag, version, model_json, trained_at) VALUES "
                     "('Outdoor', 9, '{\"mine\": true}', '2026-02-01T00:00:00')")
    settings = server.settings()
    settings.update({"tag_weights": {"Outdoor": 1.0}, "custom_tags": ["Sunset"],
                     "smart_collections": [{"id": "fav", "name": "Favourites", "rule": "a"}],
                     "privacy": {"enabled": True, "pin_hash": "this-server"}})
    with open(server.settings_file, "w") as f:
        json.dump(settings, f)
    os.makedirs(os.path.dirname(server.trash_index_file), exist_ok=True)
    with open(server.trash_index_file, "w") as f:
        json.dump({"items": [{"trash_id": "t1", "original_path": "gone.mp4"}]}, f)
    with open(server.auth_file, "w") as f:
        json.dump({"users": {"admin": {"username": "admin", "groups": ["Admin"]}},
                   "groups": {}, "source_access": {"users": {}, "groups": {}}}, f)
    with open(server.config_file, "w") as f:
        json.dump({"api_id": 2, "api_hash": "busy-hash", "base_path": server.base_path}, f)
    return server


@pytest.fixture
def incoming(source, tmp_path):  # noqa: F811
    """The source library with a bit more: a settings difference, a collection, a session file."""
    settings = source.settings()
    settings.update({"tag_weights": {"Outdoor": 1.2, "Beach": 0.9}, "custom_tags": ["sunset", "Harbour"],
                     "smart_collections": [{"id": "fav", "name": "Favourites", "rule": "b"},
                                           {"id": "night", "name": "Night", "rule": "c"}],
                     "privacy": {"enabled": False}})
    with open(source.settings_file, "w") as f:
        json.dump(settings, f)
    with _db(source.session_file) as conn:
        conn.execute("CREATE TABLE sessions (dc_id INTEGER, auth_key BLOB)")
        conn.execute("INSERT INTO sessions VALUES (2, x'00')")
    return source


def _export(server, tmp_path, **kw):
    bundle = str(tmp_path / "bundle")
    mig.export_bundle(server, bundle, **kw, **QUIET)
    return bundle


def _meta(server, key):
    return json.loads(_rows(server.db_file, f"SELECT metadata_json FROM videos WHERE path='{key}'")[0][0])


def test_non_empty_library_needs_merge_or_replace(incoming, busy_target, tmp_path):
    bundle = _export(incoming, tmp_path)
    with pytest.raises(mig.MigrationError, match="--merge"):
        mig.import_bundle(busy_target, bundle, **QUIET)


def test_merge_keeps_both_libraries(incoming, busy_target, tmp_path):
    bundle = _export(incoming, tmp_path)
    result = mig.import_bundle(busy_target, bundle, merge=True, **QUIET)
    assert result["mode"] == "merge"
    assert (result["videos_new"], result["videos_renamed"], result["videos_already_here"]) == (0, 1, 1)
    keys = {r[0] for r in _rows(busy_target.db_file, "SELECT path FROM videos")}
    renamed = result["renamed_sample"][0]["to"]
    assert renamed.startswith("2026-01-02/saved__imported-") and renamed.endswith(".mp4")
    assert keys == {"2026-01-02/saved.mp4", "mine/copy.mp4", renamed}
    # This server's video at the clashing path is untouched; the incoming one sits beside it.
    with open(os.path.join(busy_target.download_dir, "2026-01-02", "saved.mp4"), "rb") as f:
        assert f.read() == b"a different video at the same path"
    with open(os.path.join(busy_target.download_dir, *renamed.split("/")), "rb") as f:
        assert f.read() == b"saved-video"
    # The duplicate wasn't copied again.
    assert not os.path.exists(os.path.join(busy_target.download_dir, "2026-01-03", "channel.mp4"))


def test_renamed_video_keeps_its_data_and_files(incoming, busy_target, tmp_path):
    bundle = _export(incoming, tmp_path)
    result = mig.import_bundle(busy_target, bundle, merge=True, user_map={"alice": "alice"}, **QUIET)
    renamed = result["renamed_sample"][0]["to"]
    meta = _meta(busy_target, renamed)
    assert meta["transcript_text"] == "synthetic transcript"
    assert meta["merged_from_path"] == "2026-01-02/saved.mp4"
    labels = dict(_rows(busy_target.db_file, f"SELECT tag, label_source FROM video_tag_labels WHERE path='{renamed}'"))
    assert labels == {"Outdoor": "user_added", "Night": "user_corrected"}
    assert _rows(busy_target.db_file, f"SELECT 1 FROM video_raw_scores WHERE path='{renamed}'")
    assert os.path.isfile(os.path.join(busy_target.base_path, "thumbs", mm.thumb_name(renamed)))
    feedback = json.load(open(os.path.join(busy_target.base_path, "feedback.json")))
    assert renamed in feedback["manual_overrides"]
    assert "2026-01-02/saved.mp4" not in feedback["manual_overrides"]  # this server's video had no override
    assert _rows(busy_target.db_file, "SELECT video_path FROM tag_suggestions")[0][0] == renamed
    # This server's own labels on its clashing video are unchanged.
    assert _rows(busy_target.db_file,
                 "SELECT label_source FROM video_tag_labels WHERE path='2026-01-02/saved.mp4'")[0][0] == "user_confirmed"


def test_duplicate_fills_gaps_and_takes_peoples_decisions(incoming, busy_target, tmp_path):
    with _db(incoming.db_file) as conn:
        conn.execute("INSERT INTO video_tag_labels(path, tag, label_source, created_at) VALUES "
                     "('2026-01-03/channel.mp4', 'Night', 'user_added', '2026-01-01T00:00:00')")
        meta = json.loads(conn.execute("SELECT metadata_json FROM videos WHERE path='2026-01-03/channel.mp4'")
                          .fetchone()[0])
        meta["transcript_text"] = "only the incoming server transcribed this"
        conn.execute("UPDATE videos SET metadata_json=? WHERE path='2026-01-03/channel.mp4'", (json.dumps(meta),))
        conn.execute("UPDATE video_tag_labels SET label_source='user_confirmed' "
                     "WHERE path='2026-01-03/channel.mp4' AND tag='Outdoor'")
    bundle = _export(incoming, tmp_path)
    mig.import_bundle(busy_target, bundle, merge=True, **QUIET)
    meta = _meta(busy_target, "mine/copy.mp4")
    assert meta["transcript_text"] == "only the incoming server transcribed this"
    labels = dict(_rows(busy_target.db_file, "SELECT tag, label_source FROM video_tag_labels WHERE path='mine/copy.mp4'"))
    # A person's decision replaces the AI's; a new person decision is added.
    assert labels == {"Outdoor": "user_confirmed", "Night": "user_added"}
    # The duplicate keeps this server's tags and scores.
    assert json.loads(_rows(busy_target.db_file, "SELECT tags_json FROM videos WHERE path='mine/copy.mp4'")[0][0]) == ["Outdoor"]


def test_settings_models_trash_and_accounts(incoming, busy_target, tmp_path):
    with open(incoming.trash_index_file, "w") as f:
        json.dump({"items": [{"trash_id": "t1", "original_path": "other.mp4", "trash_video_rel": "t1/other.mp4",
                              "original_root": "/old"}]}, f)
    os.makedirs(os.path.join(incoming.base_path, "trash", "t1"), exist_ok=True)
    with open(os.path.join(incoming.base_path, "trash", "t1", "other.mp4"), "wb") as f:
        f.write(b"trashed elsewhere")
    bundle = _export(incoming, tmp_path)
    result = mig.import_bundle(busy_target, bundle, merge=True, **QUIET)
    settings = busy_target.settings()
    assert settings["tag_weights"] == {"Outdoor": 1.0, "Beach": 0.9}
    assert "tag_weights.Outdoor" in result["settings"]["kept_this_server"]
    assert settings["custom_tags"] == ["Sunset", "Harbour"]
    assert [c["id"] for c in settings["smart_collections"]] == ["fav", "fav-imported", "night"]
    assert settings["privacy"] == {"enabled": True, "pin_hash": "this-server"}
    assert settings["download_directory"] == busy_target.download_dir
    # Learned models stay this server's.
    assert [tuple(r) for r in _rows(busy_target.db_file, "SELECT version FROM learned_tag_models")] == [(9,)]
    # Trash: both items; the incoming one gets a free id and its folder follows.
    trash = json.load(open(busy_target.trash_index_file))["items"]
    assert [i["trash_id"] for i in trash] == ["t1", "t1-imported"]
    assert trash[1]["trash_video_rel"] == "t1-imported/other.mp4"
    assert trash[1]["original_root"] == busy_target.download_dir
    assert os.path.isfile(os.path.join(busy_target.base_path, "trash", "t1-imported", "other.mp4"))
    # Accounts: incoming users added, this server's admin kept.
    users = json.load(open(busy_target.auth_file))["users"]
    assert {"admin", "alice", "bob"} <= set(users)
    assert users["admin"]["groups"] == ["Admin"]
    # Audit history from the other server is kept and marked.
    actions = [r[0] for r in _rows(busy_target.db_file, "SELECT action FROM audit_log")]
    assert actions[-1] == "migration.merge"


def test_keep_this_servers_telegram(incoming, busy_target, tmp_path):
    bundle = _export(incoming, tmp_path, include_telegram_session=True)
    mig.import_bundle(busy_target, bundle, merge=True, telegram="keep", **QUIET)
    ids = {r[0] for r in _rows(busy_target.db_file, "SELECT message_id FROM message_ids")}
    # This server's own ids stay; the incoming account's Saved Messages id and bare id don't come over.
    assert ids == {f"{TARGET_ACCOUNT}:5", f"{CHANNEL}:42"}
    assert json.load(open(busy_target.config_file))["api_hash"] == "busy-hash"
    assert not os.path.exists(busy_target.session_file)
    meta = dict(_rows(busy_target.db_file, "SELECT key, value FROM app_meta"))
    assert meta["telegram_account_id"] == TARGET_ACCOUNT
    # Items keep the account that downloaded them, so the backfill can tell them apart.
    assert _meta(busy_target, "2026-01-02/saved.mp4")["telegram_account_id"] == TARGET_ACCOUNT


def test_use_incoming_telegram(incoming, busy_target, tmp_path):
    bundle = _export(incoming, tmp_path, include_telegram_session=True)
    result = mig.import_bundle(busy_target, bundle, merge=True, telegram="incoming", **QUIET)
    ids = {r[0] for r in _rows(busy_target.db_file, "SELECT message_id FROM message_ids")}
    # The incoming login's ids all come over; this server's Saved Messages id is dropped.
    assert ids == {f"{SOURCE_ACCOUNT}:7", f"{CHANNEL}:42", "99"}
    assert os.path.isfile(busy_target.session_file)
    assert json.load(open(busy_target.config_file))["api_hash"] == "x"
    assert os.path.isfile(result["telegram_backups"]["config"])
    meta = dict(_rows(busy_target.db_file, "SELECT key, value FROM app_meta"))
    assert meta["telegram_account_id"] == SOURCE_ACCOUNT
    assert meta["migration_telegram_reconciled"] == "1"
    # This server's old Saved Messages item is marked as the other account's.
    old = _meta(busy_target, "2026-01-02/saved.mp4")
    assert not mig.item_fetchable_by_account(old, SOURCE_ACCOUNT)


def test_incoming_telegram_needs_the_session_in_the_bundle(incoming, busy_target, tmp_path):
    bundle = _export(incoming, tmp_path)
    with pytest.raises(mig.MigrationError, match="include-telegram-session"):
        mig.import_bundle(busy_target, bundle, merge=True, telegram="incoming", **QUIET)
    assert len(_rows(busy_target.db_file, "SELECT * FROM videos")) == 2


def test_new_server_can_take_the_incoming_login(incoming, target, tmp_path):
    bundle = _export(incoming, tmp_path, include_telegram_session=True)
    mig.import_bundle(target, bundle, telegram="incoming", **QUIET)
    assert os.path.isfile(target.session_file)
    meta = dict(_rows(target.db_file, "SELECT key, value FROM app_meta"))
    assert meta["telegram_account_id"] == SOURCE_ACCOUNT
    assert meta["migration_telegram_reconciled"] == "1"


def test_cli_merge(incoming, busy_target, tmp_path, capsys):
    bundle = str(tmp_path / "bundle")
    assert mig.main(["--app-dir", incoming.app_dir, "export", bundle, "--include-telegram-session"]) == 0
    assert mig.main(["--app-dir", busy_target.app_dir, "import", bundle, "--merge", "--telegram", "keep"]) == 0
    out = capsys.readouterr().out
    assert "1 renamed" in out and "1 already here" in out


def test_renamed_key_is_unique():
    taken = {"a/b__imported-12345678.mp4"}
    assert mm.renamed_key("a/b.mp4", "1234567890", taken, os.devnull + "-nowhere") == "a/b__imported-12345678-2.mp4"
