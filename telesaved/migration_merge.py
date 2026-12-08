# telesaved/migration_merge.py — merge a migration bundle into a library that already has videos
#
# telesaved-migrate import --merge combines two running TeleSaved libraries. The receiving
# server ("this server") keeps everything it has; the bundle ("incoming") is added around it:
#
#   * Same video on both (same SHA-256): this server's copy and its tags and scores stay. The
#     incoming copy isn't placed; people's tag decisions, a manual override, a transcript and
#     other fields this server lacks are filled in from it.
#   * Same library path, different video: the incoming video is renamed
#     ("name__imported-<sha8>.ext"). Its thumbnail, preview, scene images, Telegram sidecar,
#     labels, raw scores, override, suggestions and feedback history follow the new name.
#   * Settings: this server's weights, thresholds, prompts and other values win. Tags, prompts,
#     sources, collections and rules it doesn't have are added; differences are reported.
#   * Learned models stay this server's. Retrain afterwards to learn from the combined decisions.
#   * Accounts: as for a new server (telesaved.migration.merge_accounts).
#   * Telegram: --telegram keep (this server's login) or incoming (the bundle's). Seen-message ids
#     from the account that isn't kept are reduced to channel ids, which every account shares.
#
# Same rules as telesaved.migration: plan everything first, place and check files, back up, then
# change data. Stdlib only.

import hashlib
import json
import os
import posixpath
import shutil
from urllib.parse import quote

from telesaved.migration import (
    SAMPLE, MigrationError, _app_meta, _check_space, _chown_data_files, _connect, _drop_caches,
    _install_telegram_session, _load_target_auth, _place_files, _read_json, _safety_backup,
    _stamp_for_filename, _table_exists, _target_for, _write_json, hash_file, is_channel_message_key,
    merge_accounts, now_stamp,
)

# Settings merged key by key (this server's value wins on a clash).
SETTINGS_DICT_MERGE = ("tag_weights", "tag_thresholds", "tag_prompts", "tag_metadata", "source_profiles")
SETTINGS_LIST_UNION = ("custom_tags", "video_sources")
SETTINGS_LIST_BY_ID = ("smart_collections", "automation_rules")
# Settings that belong to this server alone.
SETTINGS_THIS_SERVER = ("download_directory", "privacy", "learning")
# Metadata never copied onto a duplicate: it points at incoming files that aren't placed.
FILL_SKIP = {"telegram_metadata_file", "scene_timeline"}


# ── Names that follow a library path (mirror app.py / sources.py on the Linux server) ─────────

def preview_key(key):
    return str(key).replace("/", "__")


def thumb_name(key):
    return f"{preview_key(key)}.jpg"


def preview_name(key):
    return f"{preview_key(key)}.gif"


def scene_name(key, index):
    return f"{preview_key(key)}__scene_{int(index):03d}.jpg"


def sidecar_rel(key):
    digest = hashlib.sha1(str(key).encode("utf-8")).hexdigest()[:20]
    return f"telegram_metadata/{digest}.json"


def renamed_key(key, sha, taken, download_dir):
    folder, name = posixpath.split(key)
    stem, ext = posixpath.splitext(name)
    base = f"{stem}__imported-{(sha or 'nohash')[:8]}"
    for n in range(1, 10000):
        candidate_name = f"{base}{ext}" if n == 1 else f"{base}-{n}{ext}"
        candidate = posixpath.join(folder, candidate_name) if folder else candidate_name
        if candidate not in taken and not os.path.exists(os.path.join(download_dir, *candidate.split("/"))):
            return candidate
    raise MigrationError(f"Couldn't find a free name for {key}")


def _empty(value):
    return value is None or value == "" or value == [] or value == {}


def _load(value, default):
    try:
        return json.loads(value) if value else default
    except Exception:
        return default


def _columns(conn, table):
    return [row["name"] for row in conn.execute(f"PRAGMA table_info({table})")]


# ── Settings and small JSON files ─────────────────────────────────────────────────────────────

def merge_settings(target, incoming):
    """Merge incoming settings into target in place; this server's values win. Returns a report."""
    report = {"added": [], "kept_this_server": []}
    for key, value in (incoming or {}).items():
        if key in SETTINGS_THIS_SERVER:
            continue
        if key not in target:
            target[key] = value
            report["added"].append(key)
            continue
        current = target[key]
        if key in SETTINGS_DICT_MERGE and isinstance(current, dict) and isinstance(value, dict):
            for sub, sub_value in value.items():
                if sub not in current:
                    current[sub] = sub_value
                    report["added"].append(f"{key}.{sub}")
                elif current[sub] != sub_value:
                    report["kept_this_server"].append(f"{key}.{sub}")
        elif key in SETTINGS_LIST_UNION and isinstance(current, list) and isinstance(value, list):
            seen = {str(item).lower() for item in current}
            for item in value:
                if str(item).lower() not in seen:
                    current.append(item)
                    seen.add(str(item).lower())
                    report["added"].append(f"{key}: {item}")
        elif key in SETTINGS_LIST_BY_ID and isinstance(current, list) and isinstance(value, list):
            by_id = {item.get("id"): item for item in current if isinstance(item, dict)}
            for item in value:
                if not isinstance(item, dict):
                    continue
                item_id = item.get("id")
                if item_id not in by_id:
                    current.append(item)
                    by_id[item_id] = item
                    report["added"].append(f"{key}: {item.get('name') or item_id}")
                elif by_id[item_id] != item:
                    copy = dict(item)
                    copy["id"] = f"{item_id}-imported"
                    if copy.get("name"):
                        copy["name"] = f"{copy['name']} (imported)"
                    if copy["id"] not in by_id:
                        current.append(copy)
                        by_id[copy["id"]] = copy
                        report["added"].append(f"{key}: {copy.get('name') or copy['id']}")
        elif current != value:
            report["kept_this_server"].append(key)
    return report


def _merge_feedback(target, incoming, key_map, actions):
    overrides = target.setdefault("manual_overrides", {})
    added = 0
    for key, value in ((incoming or {}).get("manual_overrides") or {}).items():
        new_key = key_map.get(key, key)
        if actions.get(key) == "duplicate":
            if new_key not in overrides:
                overrides[new_key] = value
                added += 1
        elif new_key not in overrides:
            overrides[new_key] = value
            added += 1
    history = target.setdefault("history", [])
    for item in (incoming or {}).get("history") or []:
        if isinstance(item, dict):
            item = dict(item)
            if item.get("path") in key_map:
                item["path"] = key_map[item["path"]]
            history.append(item)
    return added


def _merge_trash(target, incoming, download_dir):
    """Append incoming trash items. Returns ({old_trash_id: new_trash_id}, added)."""
    items = target.setdefault("items", [])
    ids = {item.get("trash_id") for item in items if isinstance(item, dict)}
    id_map = {}
    added = 0
    for item in (incoming or {}).get("items") or []:
        if not isinstance(item, dict):
            continue
        item = json.loads(json.dumps(item))
        old_id = str(item.get("trash_id") or "")
        new_id = old_id
        n = 1
        while new_id in ids:
            n += 1
            new_id = f"{old_id}-imported{'' if n == 2 else n - 1}"
        if new_id != old_id:
            id_map[old_id] = new_id
            item["trash_id"] = new_id
            prefix = f"{old_id}/"
            if str(item.get("trash_video_rel") or "").replace("\\", "/").startswith(prefix):
                item["trash_video_rel"] = f"{new_id}/" + item["trash_video_rel"].replace("\\", "/")[len(prefix):]
            derived = item.get("derived") or {}
            for label, value in list(derived.items()):
                if isinstance(value, str) and value.replace("\\", "/").startswith(prefix):
                    derived[label] = f"{new_id}/" + value.replace("\\", "/")[len(prefix):]
                elif isinstance(value, list):
                    derived[label] = [f"{new_id}/" + v.replace("\\", "/")[len(prefix):]
                                      if isinstance(v, str) and v.replace("\\", "/").startswith(prefix) else v
                                      for v in value]
        if item.get("original_root"):
            item["original_root"] = download_dir
        item["merged_at"] = now_stamp()
        ids.add(new_id)
        items.append(item)
        added += 1
    return id_map, added


# ── Plan ──────────────────────────────────────────────────────────────────────────────────────

def _target_index(server, conn, log):
    """This server's library keys and a {sha256: key} map (hashing files whose sha isn't stored)."""
    keys = set()
    by_sha = {}
    hashed = 0
    for row in conn.execute("SELECT path, metadata_json FROM videos ORDER BY path"):
        key = row["path"]
        keys.add(key)
        meta = _load(row["metadata_json"], {})
        sha = str(meta.get("sha256") or meta.get("hash") or "")
        if not sha:
            path = server.find_video(key)
            if path:
                sha = hash_file(path)
                hashed += 1
        if sha:
            by_sha.setdefault(sha, key)
    if hashed:
        log(f"Hashed {hashed} videos on this server that had no stored checksum")
    return keys, by_sha, hashed


def _same_file(path, entry):
    return (os.path.isfile(path) and os.path.getsize(path) == int(entry.get("size") or 0)
            and hash_file(path) == entry.get("sha256"))


def plan_merge(server, bundle, manifest, log=print):
    """Work out where every incoming video and file goes, without changing anything."""
    download_dir = server.download_dir
    with _connect(server.db_file) as conn:
        target_keys, by_sha, hashed = _target_index(server, conn, log)
    with _connect(os.path.join(bundle, "data", "telesaved.db")) as conn:
        incoming = {row["path"]: _load(row["metadata_json"], {})
                    for row in conn.execute("SELECT path, metadata_json FROM videos ORDER BY path")}
    files_by_key = manifest.get("videos") or {}
    key_map, actions = {}, {}
    taken = set(target_keys)
    for key, meta in incoming.items():
        sha = str((files_by_key.get(key) or {}).get("sha256") or meta.get("sha256") or "")
        if sha and sha in by_sha:
            key_map[key], actions[key] = by_sha[sha], "duplicate"
            continue
        dst = os.path.join(download_dir, *key.split("/"))
        entry = files_by_key.get(key)
        clash = key in taken or (os.path.exists(dst) and not (entry and _same_file(dst, entry)))
        if clash:
            key_map[key], actions[key] = renamed_key(key, sha, taken, download_dir), "renamed"
        else:
            key_map[key], actions[key] = key, "new"
        taken.add(key_map[key])
        if sha:
            by_sha.setdefault(sha, key_map[key])

    # Which incoming video each derived file belongs to.
    thumb_owner = {thumb_name(k): k for k in incoming}
    preview_owner = {preview_name(k): k for k in incoming}
    sidecar_owner = {sidecar_rel(k): k for k in incoming}
    scene_owner = {}
    for key, meta in incoming.items():
        timeline = meta.get("scene_timeline") if isinstance(meta.get("scene_timeline"), dict) else {}
        for scene in timeline.get("scenes") or []:
            if isinstance(scene, dict) and scene.get("thumbnail_file"):
                scene_owner[scene["thumbnail_file"]] = (key, scene.get("index") or 0)
    basename_owners = {}
    for key in incoming:
        basename_owners.setdefault(posixpath.basename(key), []).append(key)
    target_trash = _read_json(server.trash_index_file, {"items": []}) or {"items": []}

    placements, skipped = [], {"duplicate": 0, "conflict": 0}
    trash_renames = {}
    for entry in manifest.get("files") or []:
        rel = entry["path"]
        parts = rel.split("/")
        top, name = parts[0], parts[-1]
        owner, new_rel = None, rel
        if top == "library":
            owner = "/".join(parts[1:])
            new_rel = "library/" + key_map.get(owner, owner)
        elif top == "thumbs" and len(parts) == 2 and name in thumb_owner:
            owner = thumb_owner[name]
            new_rel = "thumbs/" + thumb_name(key_map[owner])
        elif top == "previews" and len(parts) == 2 and name in preview_owner:
            owner = preview_owner[name]
            new_rel = "previews/" + preview_name(key_map[owner])
        elif top == "scenes" and len(parts) == 2 and name in scene_owner:
            owner, index = scene_owner[name]
            if actions[owner] == "renamed" and index:
                new_rel = "scenes/" + scene_name(key_map[owner], index)
        elif top == "telegram_metadata" and rel in sidecar_owner:
            owner = sidecar_owner[rel]
            new_rel = sidecar_rel(key_map[owner])
        elif top == "frames" and len(parts) >= 3:
            owners = basename_owners.get(parts[1], [])
            if any(actions.get(o) != "new" for o in owners):
                skipped["duplicate"] += 1  # frames are a cache keyed by file name; regenerated on rescore
                continue
        if owner is not None and actions.get(owner) == "duplicate":
            skipped["duplicate"] += 1
            continue
        placements.append([rel, new_rel, entry])

    # Trash folders whose id this server already uses get the id _merge_trash will give them.
    incoming_trash = _read_json(os.path.join(bundle, "data", "trash_index.json"), {"items": []}) or {"items": []}
    preview_ids = {i.get("trash_id") for i in target_trash.get("items") or [] if isinstance(i, dict)}
    for item in incoming_trash.get("items") or []:
        old_id = str((item or {}).get("trash_id") or "")
        new_id, n = old_id, 1
        while new_id in preview_ids:
            n += 1
            new_id = f"{old_id}-imported{'' if n == 2 else n - 1}"
        preview_ids.add(new_id)
        if new_id != old_id:
            trash_renames[old_id] = new_id
    for item in placements:
        parts = item[1].split("/")
        if parts[0] == "trash" and len(parts) >= 3 and trash_renames.get(parts[1]):
            item[1] = "/".join(["trash", trash_renames[parts[1]]] + parts[2:])

    final = []
    for rel, new_rel, entry in placements:
        dst, root = _target_for(server, new_rel)
        src = os.path.join(bundle, "media", *rel.split("/"))
        if not os.path.isfile(src):
            raise MigrationError(f"The bundle is missing {rel}. Run verify, then copy the bundle again.")
        if os.path.exists(dst) and not _same_file(dst, entry):
            if rel.startswith("library/"):
                raise MigrationError(f"{new_rel} already exists here with different content. Nothing was changed.")
            skipped["conflict"] += 1  # a derived file this server already has: keep its own
            continue
        final.append((src, dst, root, entry))
    return {
        "key_map": key_map,
        "actions": actions,
        "incoming": incoming,
        "placements": final,
        "skipped_files": skipped,
        "hashed_on_target": hashed,
    }


# ── Merge ─────────────────────────────────────────────────────────────────────────────────────

def _rekey_metadata(meta, old_key, new_key):
    meta = dict(meta)
    meta["merged_from_path"] = old_key
    if meta.get("telegram_metadata_file"):
        meta["telegram_metadata_file"] = sidecar_rel(new_key)
    timeline = meta.get("scene_timeline")
    if isinstance(timeline, dict):
        timeline = json.loads(json.dumps(timeline))
        for scene in timeline.get("scenes") or []:
            index = scene.get("index") if isinstance(scene, dict) else None
            if index:
                scene["thumbnail_file"] = scene_name(new_key, index)
                scene["thumbnail_url"] = f"/scenes/{quote(scene_name(new_key, index))}"
        meta["scene_timeline"] = timeline
    return meta


def _merge_database(server, bundle, plan, *, telegram, incoming_account, user_map, manifest):
    key_map, actions = plan["key_map"], plan["actions"]
    renamed_users = {old: new for old, new in user_map.items() if old != new}
    stats = {"videos_added": 0, "videos_renamed": 0, "duplicates": 0, "duplicate_fields_filled": 0,
             "labels_added": 0, "raw_scores_added": 0, "suggestions_added": 0, "audit_rows_added": 0,
             "seen_ids_added": 0, "seen_ids_dropped": 0}
    with _connect(os.path.join(bundle, "data", "telesaved.db")) as src, _connect(server.db_file) as dst:
        target_account = _app_meta(dst, "telegram_account_id")
        video_cols = [c for c in _columns(src, "videos") if c in set(_columns(dst, "videos"))]
        dup_rows = []
        for row in src.execute(f"SELECT {', '.join(video_cols)} FROM videos ORDER BY path"):
            row = dict(row)
            key = row["path"]
            new_key, action = key_map[key], actions[key]
            meta = _load(row.get("metadata_json"), {})
            if incoming_account and meta.get("message_id") not in (None, "") and not meta.get("telegram_account_id"):
                meta["telegram_account_id"] = incoming_account
            if action == "duplicate":
                dup_rows.append((new_key, row, meta))
                continue
            if action == "renamed":
                meta = _rekey_metadata(meta, key, new_key)
                stats["videos_renamed"] += 1
            row["path"] = new_key
            row["metadata_json"] = json.dumps(meta)
            dst.execute(f"INSERT INTO videos ({', '.join(video_cols)}) VALUES ({', '.join('?' for _ in video_cols)})",
                        [row[c] for c in video_cols])
            stats["videos_added"] += 1
        # Duplicates fill only what this server's row lacks.
        for new_key, row, meta in dup_rows:
            stats["duplicates"] += 1
            current = dst.execute("SELECT * FROM videos WHERE path=?", (new_key,)).fetchone()
            if current is None:
                continue
            current = dict(current)
            target_meta = _load(current.get("metadata_json"), {})
            filled = 0
            for field, value in meta.items():
                if field in FILL_SKIP or _empty(value):
                    continue
                if field not in target_meta or _empty(target_meta.get(field)):
                    target_meta[field] = value
                    filled += 1
            updates = {"metadata_json": json.dumps(target_meta)}
            if _load(current.get("embedding_json"), []) == [] and _load(row.get("embedding_json"), []):
                updates["embedding_json"] = row["embedding_json"]
                filled += 1
            for column in ("ai_signals", "audio_language"):
                if column in row and column in current and _empty(current.get(column)) and not _empty(row.get(column)):
                    updates[column] = row[column]
                    filled += 1
            dst.execute(f"UPDATE videos SET {', '.join(f'{c}=?' for c in updates)} WHERE path=?",
                        [*updates.values(), new_key])
            stats["duplicate_fields_filled"] += filled

        if _table_exists(src, "video_tag_labels"):
            for row in src.execute("SELECT path, tag, label_source, created_at FROM video_tag_labels"):
                if row["path"] not in key_map:
                    continue
                new_key = key_map[row["path"]]
                existing = dst.execute("SELECT label_source FROM video_tag_labels WHERE path=? AND tag=?",
                                       (new_key, row["tag"])).fetchone()
                if actions[row["path"]] == "duplicate":
                    # A person's decision beats the AI's; this server's own decisions stay.
                    if row["label_source"] == "ai_inferred" or (existing and existing["label_source"] != "ai_inferred"):
                        continue
                elif existing:
                    continue
                dst.execute("INSERT OR REPLACE INTO video_tag_labels(path, tag, label_source, created_at) "
                            "VALUES (?, ?, ?, ?)", (new_key, row["tag"], row["label_source"], row["created_at"]))
                stats["labels_added"] += 1

        if _table_exists(src, "video_raw_scores"):
            for row in src.execute("SELECT path, entry_json, updated_at FROM video_raw_scores"):
                if row["path"] not in key_map:
                    continue
                cur = dst.execute("INSERT OR IGNORE INTO video_raw_scores(path, entry_json, updated_at) VALUES (?, ?, ?)",
                                  (key_map[row["path"]], row["entry_json"], row["updated_at"]))
                stats["raw_scores_added"] += cur.rowcount

        if _table_exists(src, "tag_suggestions"):
            for row in src.execute("SELECT tag, suggested_by, video_path, created_at, status FROM tag_suggestions"):
                dst.execute("INSERT INTO tag_suggestions (tag, suggested_by, video_path, created_at, status) "
                            "VALUES (?, ?, ?, ?, ?)",
                            (row["tag"], renamed_users.get(row["suggested_by"], row["suggested_by"]),
                             key_map.get(row["video_path"], row["video_path"]), row["created_at"], row["status"]))
                stats["suggestions_added"] += 1

        if _table_exists(src, "audit_log"):
            for row in src.execute("SELECT actor, action, detail, created_at FROM audit_log ORDER BY id"):
                dst.execute("INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?, ?, ?, ?)",
                            (row["actor"], row["action"], f"[merged] {row['detail'] or ''}"[:240], row["created_at"]))
                stats["audit_rows_added"] += 1

        for row in src.execute("SELECT hash FROM content_hashes"):
            dst.execute("INSERT OR IGNORE INTO content_hashes(hash) VALUES (?)", (row["hash"],))

        # Seen-message ids: the kept login keeps all of its own; the other account's are only
        # meaningful for channels.
        # Prune this server's account-specific ids first, so the incoming login's own ids survive.
        if telegram == "incoming" and not (target_account and target_account == incoming_account):
            for row in dst.execute("SELECT message_id FROM message_ids").fetchall():
                if not is_channel_message_key(row["message_id"]):
                    dst.execute("DELETE FROM message_ids WHERE message_id=?", (row["message_id"],))
                    stats["seen_ids_dropped"] += 1
        keep_incoming_ids = telegram == "incoming" or (incoming_account and incoming_account == target_account)
        for row in src.execute("SELECT message_id, value_json FROM message_ids"):
            if keep_incoming_ids or is_channel_message_key(row["message_id"]):
                cur = dst.execute("INSERT OR IGNORE INTO message_ids(message_id, value_json) VALUES (?, ?)",
                                  (row["message_id"], row["value_json"]))
                stats["seen_ids_added"] += cur.rowcount

        # Stamp this server's own Telegram items so the metadata backfill can tell them apart.
        if target_account:
            inserted = {key_map[k] for k, action in actions.items() if action != "duplicate"}
            for row in dst.execute("SELECT path, metadata_json FROM videos").fetchall():
                meta = _load(row["metadata_json"], {})
                if row["path"] not in inserted and meta.get("message_id") not in (None, "") \
                        and not meta.get("telegram_account_id"):
                    meta["telegram_account_id"] = target_account
                    dst.execute("UPDATE videos SET metadata_json=? WHERE path=?", (json.dumps(meta), row["path"]))

        for key, value in (("migration_merged_at", now_stamp()),
                           ("migration_merged_from_version", str(manifest.get("app_version") or "")),
                           ("migration_merged_telegram", telegram)):
            dst.execute("INSERT OR REPLACE INTO app_meta(key, value) VALUES (?, ?)", (key, value))
        if telegram == "incoming":
            dst.execute("INSERT OR REPLACE INTO app_meta(key, value) VALUES ('migration_telegram_reconciled', '1')")
            if incoming_account:
                dst.execute("INSERT OR REPLACE INTO app_meta(key, value) VALUES ('telegram_account_id', ?)",
                            (incoming_account,))
            else:
                dst.execute("DELETE FROM app_meta WHERE key='telegram_account_id'")
        detail = (f"Merged {len(key_map)} videos from TeleSaved {manifest.get('app_version') or '?'}: "
                  f"{stats['videos_added'] - stats['videos_renamed']} new, {stats['videos_renamed']} renamed, "
                  f"{stats['duplicates']} already here; Telegram: {telegram}")
        dst.execute("INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?, ?, ?, ?)",
                    ("system", "migration.merge", detail[:240], now_stamp()))
        stats["target_telegram_account"] = target_account
    return stats


def merge_bundle(server, bundle, manifest, accounts, *, user_map, create_users, move, telegram, owner_ids,
                 log=print):
    """Combine a bundle with this server's library. Called by migration.import_bundle(merge=True)."""
    plan = plan_merge(server, bundle, manifest, log=log)
    _check_space(server, plan["placements"], move)
    log(f"Placing {len(plan['placements'])} files")
    placed = _place_files(plan["placements"], move=move, owner_ids=owner_ids, log=log)

    stamp = _stamp_for_filename()
    safety = _safety_backup(server, stamp)
    log(f"Backed up this server's data to {safety['backup']}")
    incoming_account = str((manifest.get("source") or {}).get("telegram_account_id") or "")
    stats = _merge_database(server, bundle, plan, telegram=telegram, incoming_account=incoming_account,
                            user_map=user_map, manifest=manifest)

    settings = server.settings()
    settings_report = merge_settings(settings, _read_json(os.path.join(bundle, "data", "settings.json"), {}) or {})
    _write_json(server.settings_file, settings)
    feedback_path = os.path.join(server.base_path, "feedback.json")
    feedback = _read_json(feedback_path, {}) or {}
    overrides_added = _merge_feedback(feedback, _read_json(os.path.join(bundle, "data", "feedback.json"), {}) or {},
                                      plan["key_map"], plan["actions"])
    _write_json(feedback_path, feedback)
    mappings_path = os.path.join(server.base_path, "tag_mappings.json")
    mappings = _read_json(mappings_path, {}) or {}
    for key, value in (_read_json(os.path.join(bundle, "data", "tag_mappings.json"), {}) or {}).items():
        mappings.setdefault(key, value)
    _write_json(mappings_path, mappings)
    trash = _read_json(server.trash_index_file, {"items": []}) or {"items": []}
    _id_map, trash_added = _merge_trash(trash, _read_json(os.path.join(bundle, "data", "trash_index.json"),
                                                          {"items": []}) or {"items": []}, server.download_dir)
    _write_json(server.trash_index_file, trash)
    _drop_caches(server)

    target_auth = _load_target_auth(server)
    account_result = merge_accounts(target_auth, accounts, user_map, create_users=create_users)
    _write_json(server.auth_file, target_auth, private=True)
    telegram_backups = _install_telegram_session(server, bundle, stamp, owner_ids) if telegram == "incoming" else {}
    _chown_data_files(server, owner_ids)

    renamed = sorted((old, new) for old, new in plan["key_map"].items() if plan["actions"][old] == "renamed")
    result = {
        "ok": True,
        "mode": "merge",
        "imported_at": now_stamp(),
        "bundle": os.path.abspath(bundle),
        "source_version": manifest.get("app_version"),
        "videos": len(plan["key_map"]),
        "videos_new": stats["videos_added"] - stats["videos_renamed"],
        "videos_renamed": stats["videos_renamed"],
        "videos_already_here": stats["duplicates"],
        "renamed_sample": [{"from": o, "to": n} for o, n in renamed[:SAMPLE]],
        "files": len(plan["placements"]),
        "files_placed": placed,
        "files_skipped": plan["skipped_files"],
        "hashed_on_this_server": plan["hashed_on_target"],
        "database": stats,
        "overrides_added": overrides_added,
        "trash_items_added": trash_added,
        "settings": {"added": settings_report["added"][:200],
                     "kept_this_server": settings_report["kept_this_server"][:200]},
        "download_dir": server.download_dir,
        "telegram": telegram,
        "telegram_source_account": incoming_account,
        "telegram_backups": telegram_backups,
        "accounts": account_result,
        "user_map": user_map,
        "safety_backup": safety,
        "next_steps": ["Retrain learning (AI Tag Studio → Learning) so the models learn from both libraries' "
                       "decisions; until then they reflect this server's decisions only."],
    }
    _write_json(os.path.join(server.base_path, f"migration-merge-{stamp}.json"), result)
    return result
