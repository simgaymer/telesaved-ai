"""Server migration bundle (telesaved-migrate): export, verify, import and identity remapping.

Two synthetic "servers" live side by side in temp folders. Every video, label, user and
Telegram id below is made up; nothing comes from a live instance.
"""

import json
import os
import sqlite3

import pytest

import telesaved.migration as mig

_db = mig._connect

SOURCE_ACCOUNT = "111111"
CHANNEL = "-1001234567890"


def _schema_sql(app_module):
    with _db(app_module.DB_FILE) as conn:
        return [row[0] for row in conn.execute(
            "SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'")]


def _make_server(tmp_path, name, schema, *, base_rel="data", download_rel=None):
    root = tmp_path / name
    app_dir = root / "app"
    base = root / base_rel
    app_dir.mkdir(parents=True)
    base.mkdir(parents=True)
    (app_dir / "config.json").write_text(json.dumps({"api_id": 1, "api_hash": "x", "base_path": str(base)}))
    (app_dir / "app.py").write_text('APP_VERSION = "9.9.9"\n')
    with _db(base / "telesaved.db") as conn:
        for sql in schema:
            conn.execute(sql)
        conn.execute("INSERT OR REPLACE INTO app_meta(key, value) VALUES ('schema_version', '3')")
    settings = {"tag_weights": {"Outdoor": 1.2}, "tag_thresholds": {"Outdoor": 0.3}}
    if download_rel:
        settings["download_directory"] = str(root / download_rel)
        (root / download_rel).mkdir(parents=True)
    (base / "settings.json").write_text(json.dumps(settings))
    return mig.Server(str(app_dir))


def _add_video(server, key, *, content, meta=None, labels=(), raw=None):
    path = os.path.join(server.download_dir, *key.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(content)
    meta = {"sha256": mig.hash_file(path), **(meta or {})}
    with _db(server.db_file) as conn:
        conn.execute(
            "INSERT INTO videos(path, tags_json, scores_json, embedding_json, metadata_json, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (key, json.dumps(["Outdoor"]), json.dumps({"Outdoor": 0.9}), json.dumps([0.1, 0.2]),
             json.dumps(meta), "2026-01-01T00:00:00"))
        for tag, source in labels:
            conn.execute("INSERT INTO video_tag_labels(path, tag, label_source, created_at) VALUES (?,?,?,?)",
                         (key, tag, source, "2026-01-01T00:00:00"))
        if raw is not None:
            conn.execute("INSERT INTO video_raw_scores(path, entry_json, updated_at) VALUES (?,?,?)",
                         (key, json.dumps(raw), "2026-01-01T00:00:00"))
    thumb = os.path.join(server.base_path, "thumbs", key.replace("/", "__") + ".jpg")
    os.makedirs(os.path.dirname(thumb), exist_ok=True)
    with open(thumb, "wb") as f:
        f.write(b"thumb-" + content)
    return path


@pytest.fixture
def schema(app_module):
    return _schema_sql(app_module)


@pytest.fixture
def source(tmp_path, schema):
    server = _make_server(tmp_path, "old", schema, download_rel="media")
    _add_video(server, "2026-01-02/saved.mp4", content=b"saved-video",
               meta={"source_ref": "me", "message_id": 7, "message_key": f"{SOURCE_ACCOUNT}:7",
                     "transcript_text": "synthetic transcript"},
               labels=[("Outdoor", "user_added"), ("Night", "user_corrected")],
               raw={"raw": {"Outdoor": 0.5}, "bias": {}, "learned": {}, "model_version": 0})
    _add_video(server, "2026-01-03/channel.mp4", content=b"channel-video",
               meta={"source_ref": CHANNEL, "message_id": 42, "message_key": f"{CHANNEL}:42"},
               labels=[("Outdoor", "ai_inferred")])
    with _db(server.db_file) as conn:
        conn.executemany("INSERT INTO message_ids(message_id, value_json) VALUES (?, ?)",
                         [(k, json.dumps(k)) for k in (f"{SOURCE_ACCOUNT}:7", f"{CHANNEL}:42", "99")])
        conn.execute("INSERT INTO learned_tag_models(tag, version, model_json, trained_at) VALUES "
                     "('Outdoor', 3, '{}', '2026-01-01T00:00:00')")
        conn.execute("INSERT INTO tag_suggestions(tag, suggested_by, video_path, created_at, status) "
                     "VALUES ('Beach', 'alice', '2026-01-02/saved.mp4', '2026-01-01T00:00:00', 'pending')")
    (open(os.path.join(server.base_path, "feedback.json"), "w")).write(
        json.dumps({"manual_overrides": {"2026-01-02/saved.mp4": ["Outdoor"]}, "history": []}))
    os.makedirs(os.path.join(server.base_path, "trash"), exist_ok=True)
    with open(server.trash_index_file, "w") as f:
        json.dump({"items": [{"trash_id": "t1", "original_path": "old.mp4",
                              "original_root": server.download_dir}]}, f)
    with open(os.path.join(server.base_path, "auth.json"), "w") as f:
        json.dump({
            "users": {
                "alice": {"username": "alice", "groups": ["Users"], "password_salt": "s",
                          "password_hash": "h", "auth_backend": "local"},
                "bob": {"username": "bob", "groups": ["Editors"], "auth_backend": "ldap"},
            },
            "groups": {"Editors": {"permissions": ["library.view"]}},
            "source_access": {"users": {"alice": ["me"], "bob": [CHANNEL]}, "groups": {"Editors": [CHANNEL]}},
            "identity": {"ldap": {"bind_password": "secret-not-for-bundle"}},
        }, f)
    return server


@pytest.fixture
def target(tmp_path, schema):
    server = _make_server(tmp_path, "new", schema, base_rel="srv/telesaved", download_rel="library")
    with open(server.auth_file, "w") as f:
        json.dump({"users": {"admin": {"username": "admin", "groups": ["Admin"]},
                             "alice2": {"username": "alice2", "groups": ["Users"]}},
                   "groups": {}, "source_access": {"users": {"alice2": ["@news"]}, "groups": {}}}, f)
    return server


def _rows(db, sql):
    with _db(db) as conn:
        return conn.execute(sql).fetchall()


def test_check_reports_contents_and_unknown_account(source):
    report = mig.check_server(source)
    assert report["ok"]
    assert report["counts"]["videos"] == 2
    assert report["counts"]["transcripts"] == 1
    assert report["counts"]["person_labels"] == 2
    assert report["counts"]["raw_scores"] == 1
    assert report["counts"]["learned_models"] == 1
    # The account is derived from the Saved Messages key when the app hasn't recorded it.
    assert report["telegram_account_id"] == SOURCE_ACCOUNT


def test_check_blocks_absolute_paths_and_bundle_inside_library(source, tmp_path):
    with _db(source.db_file) as conn:
        conn.execute("INSERT INTO videos(path, updated_at) VALUES ('/abs/elsewhere.mp4', 'x')")
    report = mig.check_server(source, out_dir=os.path.join(source.base_path, "bundle"))
    codes = {i["code"] for i in report["issues"] if i["level"] == "blocking"}
    assert codes == {"absolute_paths", "bundle_inside_library"}
    with pytest.raises(mig.MigrationError):
        mig.export_bundle(source, str(tmp_path / "bundle"), log=lambda *a: None)
    result = mig.export_bundle(source, str(tmp_path / "bundle"), skip_absolute=True, log=lambda *a: None)
    assert result["skipped_unsafe"] == 1
    assert not _rows(os.path.join(result["bundle"], "data", "telesaved.db"),
                     "SELECT 1 FROM videos WHERE path LIKE '/abs/%'")


def test_export_import_moves_files_and_data_together(source, target, tmp_path):
    bundle = str(tmp_path / "bundle")
    out = mig.export_bundle(source, bundle, log=lambda *a: None)
    assert out["videos"] == 2
    assert mig.verify_bundle(bundle)["ok"]
    accounts = json.load(open(os.path.join(bundle, "data", "accounts.json")))
    assert "identity" not in accounts  # LDAP/OIDC secrets stay behind

    result = mig.import_bundle(target, bundle, user_map={"alice": "alice2"}, log=lambda *a: None)
    assert result["ok"] and result["files_placed"] == 4
    # Files land under the new download directory at the same library path, unchanged.
    for key in ("2026-01-02/saved.mp4", "2026-01-03/channel.mp4"):
        new_path = os.path.join(target.download_dir, *key.split("/"))
        assert mig.hash_file(new_path) == mig.hash_file(os.path.join(source.download_dir, *key.split("/")))
    assert os.path.isfile(os.path.join(target.base_path, "thumbs", "2026-01-02__saved.mp4.jpg"))
    # Data keyed by the same paths came along.
    assert len(_rows(target.db_file, "SELECT * FROM videos")) == 2
    assert len(_rows(target.db_file, "SELECT * FROM video_tag_labels")) == 3
    assert len(_rows(target.db_file, "SELECT * FROM video_raw_scores")) == 1
    assert _rows(target.db_file, "SELECT version FROM learned_tag_models")[0][0] == 3
    meta = json.loads(_rows(target.db_file,
                            "SELECT metadata_json FROM videos WHERE path='2026-01-02/saved.mp4'")[0][0])
    assert meta["transcript_text"] == "synthetic transcript"
    assert meta["telegram_account_id"] == SOURCE_ACCOUNT
    # Settings keep the target's own download directory; tuning comes from the bundle.
    settings = target.settings()
    assert settings["download_directory"] == target.download_dir
    assert settings["tag_weights"] == {"Outdoor": 1.2}
    assert json.load(open(os.path.join(target.base_path, "feedback.json")))["manual_overrides"]
    trash = json.load(open(target.trash_index_file))
    assert trash["items"][0]["original_root"] == target.download_dir
    # Telegram reconciliation is pending until the new server connects.
    meta_rows = dict(_rows(target.db_file, "SELECT key, value FROM app_meta"))
    assert meta_rows["migration_source_telegram_account"] == SOURCE_ACCOUNT
    assert meta_rows["migration_telegram_reconciled"] == "0"
    assert "telegram_account_id" not in meta_rows
    # A safety backup of the target's previous data exists.
    assert os.path.isfile(result["safety_backup"]["backup"])


def test_import_maps_and_creates_users(source, target, tmp_path):
    bundle = str(tmp_path / "bundle")
    mig.export_bundle(source, bundle, log=lambda *a: None)
    result = mig.import_bundle(target, bundle, user_map={"alice": "alice2"}, log=lambda *a: None)
    auth = json.load(open(target.auth_file))
    # alice -> alice2 (existing): access merged, no new account.
    assert result["accounts"]["merged"] == [{"from": "alice", "to": "alice2"}]
    assert auth["source_access"]["users"]["alice2"] == ["@news", "me"]
    assert "alice" not in auth["users"]
    # bob doesn't exist here: created with his groups and grants, custom group carried over.
    assert auth["users"]["bob"]["auth_backend"] == "ldap"
    assert auth["users"]["bob"]["groups"] == ["Editors"]
    assert auth["source_access"]["users"]["bob"] == [CHANNEL]
    assert auth["groups"]["Editors"] == {"permissions": ["library.view"]}
    # The target's own admin is untouched.
    assert auth["users"]["admin"]["groups"] == ["Admin"]
    # Pending suggestions follow the renamed user.
    assert _rows(target.db_file, "SELECT suggested_by FROM tag_suggestions")[0][0] == "alice2"


def test_import_skip_users_and_unknown_map(source, target, tmp_path):
    bundle = str(tmp_path / "bundle")
    mig.export_bundle(source, bundle, log=lambda *a: None)
    with pytest.raises(mig.MigrationError, match="carol"):
        mig.import_bundle(target, bundle, user_map={"carol": "x"}, log=lambda *a: None)
    result = mig.import_bundle(target, bundle, create_users=False, log=lambda *a: None)
    assert sorted(result["accounts"]["skipped"]) == ["alice", "bob"]
    assert set(json.load(open(target.auth_file))["users"]) == {"admin", "alice2"}


def test_import_refuses_non_empty_library_and_conflicting_files(source, target, tmp_path):
    bundle = str(tmp_path / "bundle")
    mig.export_bundle(source, bundle, log=lambda *a: None)
    # A different file already at a library path stops the import before anything changes.
    clash = os.path.join(target.download_dir, "2026-01-03", "channel.mp4")
    os.makedirs(os.path.dirname(clash))
    with open(clash, "wb") as f:
        f.write(b"something else entirely")
    with pytest.raises(mig.MigrationError, match="different content"):
        mig.import_bundle(target, bundle, log=lambda *a: None)
    assert not _rows(target.db_file, "SELECT * FROM videos")
    os.remove(clash)
    mig.import_bundle(target, bundle, log=lambda *a: None)
    with pytest.raises(mig.MigrationError, match="already has 2 videos"):
        mig.import_bundle(target, bundle, log=lambda *a: None)


def test_verify_detects_corruption_and_import_rejects_it(source, target, tmp_path):
    bundle = str(tmp_path / "bundle")
    mig.export_bundle(source, bundle, log=lambda *a: None)
    damaged = os.path.join(bundle, "media", "library", "2026-01-02", "saved.mp4")
    with open(damaged, "wb") as f:
        f.write(b"saved-vidX0")  # same size, different bytes
    report = mig.verify_bundle(bundle)
    assert not report["ok"] and report["problems"][0]["problem"] == "checksum differs"
    assert mig.verify_bundle(bundle, full=False)["ok"]  # quick check only sees sizes
    with pytest.raises(mig.MigrationError, match="checksum"):
        mig.import_bundle(target, bundle, log=lambda *a: None)
    assert not _rows(target.db_file, "SELECT * FROM videos")


def test_import_move_empties_bundle_media(source, target, tmp_path):
    bundle = str(tmp_path / "bundle")
    mig.export_bundle(source, bundle, log=lambda *a: None)
    mig.import_bundle(target, bundle, move=True, log=lambda *a: None)
    assert not os.path.exists(os.path.join(bundle, "media", "library", "2026-01-02", "saved.mp4"))
    assert os.path.isfile(os.path.join(target.download_dir, "2026-01-02", "saved.mp4"))


def test_unfinished_or_unsafe_bundle_is_refused(source, tmp_path):
    bundle = str(tmp_path / "bundle")
    mig.export_bundle(source, bundle, log=lambda *a: None)
    open(os.path.join(bundle, mig.INCOMPLETE_MARKER), "w").close()
    with pytest.raises(mig.MigrationError, match="unfinished"):
        mig.load_manifest(bundle)
    os.remove(os.path.join(bundle, mig.INCOMPLETE_MARKER))
    manifest = json.load(open(os.path.join(bundle, "manifest.json")))
    manifest["files"].append({"path": "library/../../etc/passwd", "size": 1, "sha256": "x"})
    json.dump(manifest, open(os.path.join(bundle, "manifest.json"), "w"))
    with pytest.raises(mig.MigrationError, match="Unsafe"):
        mig.load_manifest(bundle)


def test_export_resumes_and_refuses_finished_bundle(source, tmp_path):
    bundle = str(tmp_path / "bundle")
    mig.export_bundle(source, bundle, log=lambda *a: None)
    with pytest.raises(mig.MigrationError, match="finished bundle"):
        mig.export_bundle(source, bundle, log=lambda *a: None)
    open(os.path.join(bundle, mig.INCOMPLETE_MARKER), "w").close()
    assert mig.export_bundle(source, bundle, log=lambda *a: None)["videos"] == 2


def _squash_chmod(monkeypatch, folder, before=None):
    """Make chmod on folder fail as it does for root on an NFS share with root_squash."""
    real_chmod = os.chmod

    def fake_chmod(path, mode, *a, **k):
        if os.path.abspath(path) == os.path.abspath(folder):
            if before is not None:
                real_chmod(path, before)
            raise PermissionError(1, "Operation not permitted", path)
        return real_chmod(path, mode, *a, **k)

    monkeypatch.setattr(mig.os, "chmod", fake_chmod)


def test_export_refuses_open_folder_it_cannot_make_private(source, tmp_path, monkeypatch, capsys):
    bundle = tmp_path / "share"
    bundle.mkdir()
    if os.name == "posix":
        os.chmod(bundle, 0o777)
    _squash_chmod(monkeypatch, bundle)
    with pytest.raises(mig.MigrationError, match="Cannot make .* private .*root_squash"):
        mig.export_bundle(source, str(bundle), log=lambda *a: None)
    assert list(bundle.iterdir()) == []  # nothing written into the open folder
    assert mig.main(["--app-dir", source.app_dir, "export", str(bundle)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("Stopped: Cannot make") and "Traceback" not in err


@pytest.mark.skipif(os.name != "posix", reason="needs POSIX folder modes")
def test_export_accepts_private_folder_it_cannot_chmod(source, tmp_path, monkeypatch):
    bundle = tmp_path / "share"
    bundle.mkdir()
    _squash_chmod(monkeypatch, bundle, before=0o700)
    assert mig.export_bundle(source, str(bundle), log=lambda *a: None)["videos"] == 2


def test_export_reports_folder_it_cannot_create(source, tmp_path, monkeypatch):
    def denied(*a, **k):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(mig.os, "makedirs", denied)
    with pytest.raises(mig.MigrationError, match="Cannot create .*Permission denied"):
        mig.export_bundle(source, str(tmp_path / "new"), log=lambda *a: None)


def test_cli_round_trip(source, target, tmp_path, capsys):
    bundle = str(tmp_path / "bundle")
    assert mig.main(["--app-dir", source.app_dir, "check"]) == 0
    assert mig.main(["--app-dir", source.app_dir, "export", bundle]) == 0
    assert mig.main(["--app-dir", target.app_dir, "verify", bundle]) == 0
    assert mig.main(["--app-dir", target.app_dir, "import", bundle, "--map-user", "alice=alice2"]) == 0
    assert mig.main(["--app-dir", target.app_dir, "import", bundle]) == 2  # library no longer empty
    assert "Stopped:" in capsys.readouterr().err


# ── Telegram identity on the new server ──────────────────────────────────────────────────────

def test_split_message_ids_keeps_only_channel_ids():
    kept, dropped = mig.split_message_ids([f"{CHANNEL}:42", f"{SOURCE_ACCOUNT}:7", "555:3", 99, "-12345:8"])
    assert kept == [f"{CHANNEL}:42"]
    assert sorted(map(str, dropped)) == sorted(["111111:7", "555:3", "99", "-12345:8"])


def test_item_fetchable_by_account():
    saved = {"telegram_account_id": SOURCE_ACCOUNT, "message_key": f"{SOURCE_ACCOUNT}:7"}
    channel = {"telegram_account_id": SOURCE_ACCOUNT, "message_key": f"{CHANNEL}:42"}
    assert mig.item_fetchable_by_account(saved, SOURCE_ACCOUNT)
    assert not mig.item_fetchable_by_account(saved, "222222")
    assert mig.item_fetchable_by_account(channel, "222222")
    assert mig.item_fetchable_by_account({"message_key": "5:1"}, "222222")  # origin unknown: unchanged behaviour


def _pending_migration(app_module, source_account):
    app_module._state.set_app_meta("migration_source_telegram_account", source_account)
    app_module._state.set_app_meta("migration_telegram_reconciled", "0")


@pytest.fixture
def seen_ids(app_module):
    saved = set(app_module.state_ids)
    app_module.state_ids.clear()
    app_module.state_ids.update({f"{CHANNEL}:42", f"{SOURCE_ACCOUNT}:7", "99"})
    yield app_module.state_ids
    app_module.state_ids.clear()
    app_module.state_ids.update(saved)
    app_module._state.set_app_meta("migration_telegram_reconciled", "1")
    app_module.TELEGRAM_IDENTITY["account_id"] = ""


def test_reconcile_different_account_drops_account_specific_ids(app_module, seen_ids):
    _pending_migration(app_module, SOURCE_ACCOUNT)
    result = app_module.reconcile_migrated_telegram_account(222222)
    assert result == {"same_account": False, "dropped_message_ids": 2}
    assert seen_ids == {f"{CHANNEL}:42"}
    assert app_module._state.get_app_meta("telegram_account_id") == "222222"
    # Runs once: a later connect leaves the ids alone.
    seen_ids.add("333:1")
    assert app_module.reconcile_migrated_telegram_account(222222) is None
    assert "333:1" in seen_ids


def test_reconcile_same_account_keeps_ids(app_module, seen_ids):
    _pending_migration(app_module, SOURCE_ACCOUNT)
    result = app_module.reconcile_migrated_telegram_account(int(SOURCE_ACCOUNT))
    assert result == {"same_account": True, "dropped_message_ids": 0}
    assert len(seen_ids) == 3


def test_reconcile_unknown_source_account_is_treated_as_different(app_module, seen_ids):
    _pending_migration(app_module, "")
    assert app_module.reconcile_migrated_telegram_account(222222)["same_account"] is False
    assert seen_ids == {f"{CHANNEL}:42"}
