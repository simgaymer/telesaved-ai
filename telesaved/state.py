# telesaved/state.py — SQLite state backend and shared in-memory library index
#
# Architectural decisions honoured:
#   AD-1: This module owns and exclusively controls the six in-memory state dicts/sets.
#   AD-3: sqlite_lock and all sqlite3 calls live here; no other module touches SQLite.
#   AD-6: No import of app.py; config values are injected via _bind().
#
# Usage pattern
# ─────────────
#   import telesaved.state as _state
#   _state._bind({
#       "DB_FILE": ..., "STATE_FILE": ..., "BASE_PATH": ...,
#       "load_json": ..., "save_json": ..., "now_stamp": ...,
#       "format_bytes": ..., "ensure_directory": ...,
#   })
#   # After _bind(), the six globals are populated and available as:
#   _state.tags, _state.scores_store, _state.embeddings_store,
#   _state.metadata_store, _state.state_ids, _state.state_hashes
#
# app.py creates module-level aliases pointing at these objects so all
# 390+ existing call sites continue to work without modification.

import hashlib
import json
import logging
import os
import sqlite3
from collections import Counter
from contextlib import closing
from threading import Lock

logger = logging.getLogger("telesaved")

# ── Module-level config (populated by _bind) ──────────────────────────────────
_cfg: dict = {}

# ── Shared in-memory state (the six canonical globals) ───────────────────────
# All mutations go through the functions in this module (AD-1).
# These objects are populated in-place by _bind() / _rebind(), so alias
# references held by app.py always point to the same dict/set objects.
tags: dict = {}
scores_store: dict = {}
embeddings_store: dict = {}
metadata_store: dict = {}
# {path: {"raw": {tag: x}, "bias": {tag: b}, "learned": {tag: [score, share]}, "model_version": n}}
raw_scores_store: dict = {}
state_ids: set = set()
state_hashes: set = set()

# ── SQLite internals ──────────────────────────────────────────────────────────
SQLITE_SCHEMA_VERSION = 3
sqlite_lock = Lock()


def sqlite_connect():
    conn = sqlite3.connect(_cfg["DB_FILE"], timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _column_exists(conn, table, column):
    """Return True if `column` exists on `table` in the connected SQLite db."""
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r["name"] == column for r in rows)


AUDIT_LOG_TABLE = """
    CREATE TABLE IF NOT EXISTS audit_log (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        actor      TEXT NOT NULL,
        action     TEXT NOT NULL,
        detail     TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL
    )
"""


def init_sqlite_db():
    """Create and migrate the SQLite metadata store.
    Schema versions:
      1 — original schema (videos, message_ids, content_hashes, app_meta)
      2 — adds ai_signals TEXT column to videos
      3 — adds audio_language TEXT column to videos (indexed)
    """
    _cfg["ensure_directory"](_cfg["BASE_PATH"])
    with sqlite_lock:
        with sqlite_connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS message_ids (
                    message_id TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS content_hashes (
                    hash TEXT PRIMARY KEY
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS videos (
                    path TEXT PRIMARY KEY,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    scores_json TEXT NOT NULL DEFAULT '{}',
                    embedding_json TEXT NOT NULL DEFAULT '[]',
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_videos_updated_at ON videos(updated_at)")
            # ── Schema migrations (additive, column-existence-guarded) ────────
            existing_version = 1
            row = conn.execute("SELECT value FROM app_meta WHERE key='schema_version'").fetchone()
            if row:
                try:
                    existing_version = int(row["value"])
                except Exception:
                    existing_version = 1
            # v2 — ai_signals column
            if not _column_exists(conn, "videos", "ai_signals"):
                try:
                    conn.execute("ALTER TABLE videos ADD COLUMN ai_signals TEXT")
                    logger.info("DB migration: added ai_signals column")
                except Exception:
                    pass
            # v3 — audio_language column
            if not _column_exists(conn, "videos", "audio_language"):
                try:
                    conn.execute("ALTER TABLE videos ADD COLUMN audio_language TEXT")
                    logger.info("DB migration: added audio_language column")
                except Exception:
                    pass
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_videos_audio_language ON videos(audio_language)"
            )
            # video_tag_labels — always CREATE IF NOT EXISTS (safe for any version)
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS video_tag_labels (
                    path TEXT NOT NULL,
                    tag  TEXT NOT NULL,
                    label_source TEXT NOT NULL DEFAULT 'ai_inferred',
                    created_at   TEXT NOT NULL,
                    PRIMARY KEY (path, tag)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_vtl_label_source ON video_tag_labels(label_source)"
            )
            # tag_suggestions — pending user-contributed tag requests
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tag_suggestions (
                    id          INTEGER PRIMARY KEY AUTOINCREMENT,
                    tag         TEXT NOT NULL,
                    suggested_by TEXT NOT NULL,
                    video_path  TEXT NOT NULL,
                    created_at  TEXT NOT NULL,
                    status      TEXT NOT NULL DEFAULT 'pending'
                )
                """
            )
            # audit_log — immutable record of significant admin actions
            conn.execute(AUDIT_LOG_TABLE)
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_audit_log_created_at ON audit_log(created_at)"
            )
            # AI Tag Studio phase 3: raw per-tag scores of newly processed videos (instant weight
            # re-apply) and the per-tag learned models. Own tables, written per video, so the
            # videos-table upsert in persist_state_to_sqlite never touches them.
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS video_raw_scores (
                    path       TEXT PRIMARY KEY,
                    entry_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS learned_tag_models (
                    tag        TEXT PRIMARY KEY,
                    version    INTEGER NOT NULL,
                    model_json TEXT NOT NULL,
                    trained_at TEXT NOT NULL
                )
                """
            )
            # AI Tag Studio phase 4: tag changes a retrain proposes, reviewed in Review Studio.
            # A retrain deletes the pending rows and writes its own; decided rows stay as history.
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tag_proposals (
                    id            INTEGER PRIMARY KEY AUTOINCREMENT,
                    path          TEXT NOT NULL,
                    tag           TEXT NOT NULL,
                    direction     TEXT NOT NULL,
                    score         REAL NOT NULL,
                    prompt_score  REAL NOT NULL,
                    learned_score REAL NOT NULL,
                    model_version INTEGER NOT NULL,
                    created_at    TEXT NOT NULL,
                    status        TEXT NOT NULL DEFAULT 'pending',
                    decided_at    TEXT,
                    decided_by    TEXT
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_tag_proposals_status ON tag_proposals(status, tag, direction)"
            )
            conn.execute(
                "INSERT OR REPLACE INTO app_meta(key, value) VALUES (?, ?)",
                ("schema_version", str(SQLITE_SCHEMA_VERSION)),
            )
            _backfill_audio_language_once(conn)
            conn.commit()


AUDIO_LANGUAGE_BACKFILL_KEY = "audio_language_backfill_v1"


def _backfill_audio_language_once(conn):
    """Refill audio_language that save_state() wiped before the upsert fix.

    Whisper's detected language is also kept in metadata_json (audio.transcript_detected_language,
    or audio.transcript_language on older rows), which survived. Fills NULL rows only, once per
    database, recorded in app_meta so a later NULL is never overwritten. Runs inside the caller's
    transaction under sqlite_lock.
    """
    if conn.execute("SELECT 1 FROM app_meta WHERE key = ?", (AUDIO_LANGUAGE_BACKFILL_KEY,)).fetchone():
        return 0
    updates = []
    for row in conn.execute("SELECT path, metadata_json FROM videos WHERE audio_language IS NULL"):
        audio = sqlite_json_load(row["metadata_json"], {})
        audio = audio.get("audio") if isinstance(audio, dict) else None
        if not isinstance(audio, dict):
            continue
        lang = str(audio.get("transcript_detected_language") or audio.get("transcript_language") or "").strip()
        if lang:
            updates.append((lang, row["path"]))
    conn.executemany("UPDATE videos SET audio_language = ? WHERE path = ?", updates)
    conn.execute(
        "INSERT OR REPLACE INTO app_meta(key, value) VALUES (?, ?)",
        (AUDIO_LANGUAGE_BACKFILL_KEY, str(len(updates))),
    )
    if updates:
        logger.info("DB migration: restored audio_language for %d videos from transcript metadata", len(updates))
    return len(updates)


def get_app_meta(key, default=""):
    """Read one app_meta value (default when absent or unreadable)."""
    try:
        with sqlite_connect() as conn:
            row = conn.execute("SELECT value FROM app_meta WHERE key=?", (str(key),)).fetchone()
            return row["value"] if row else default
    except Exception:
        return default


def set_app_meta(key, value):
    with sqlite_lock:
        with sqlite_connect() as conn:
            conn.execute("INSERT OR REPLACE INTO app_meta(key, value) VALUES (?, ?)", (str(key), str(value)))
            conn.commit()


def sqlite_state_has_data():
    try:
        with sqlite_connect() as conn:
            cur = conn.execute("SELECT COUNT(*) AS count FROM videos")
            if int(cur.fetchone()["count"] or 0) > 0:
                return True
            cur = conn.execute("SELECT COUNT(*) AS count FROM message_ids")
            if int(cur.fetchone()["count"] or 0) > 0:
                return True
            cur = conn.execute("SELECT COUNT(*) AS count FROM content_hashes")
            return int(cur.fetchone()["count"] or 0) > 0
    except Exception as e:
        logger.exception("Unable to inspect SQLite state: %s", e)
        return False


def sqlite_json_load(value, default):
    try:
        if value is None or value == "":
            return default
        return json.loads(value)
    except Exception:
        return default


def load_state_from_sqlite(default_state=None):
    default_state = default_state or {
        "ids": [],
        "hashes": [],
        "tags": {},
        "scores": {},
        "embeddings": {},
        "metadata": {},
    }
    try:
        with sqlite_connect() as conn:
            ids = []
            for row in conn.execute("SELECT value_json FROM message_ids ORDER BY rowid"):
                ids.append(sqlite_json_load(row["value_json"], row["value_json"]))
            hashes = []
            for row in conn.execute("SELECT hash FROM content_hashes ORDER BY rowid"):
                hashes.append(row["hash"])
            tags_out = {}
            scores_out = {}
            embeddings_out = {}
            metadata_out = {}
            rows = {}
            for row in conn.execute("SELECT path, tags_json, scores_json, embedding_json, metadata_json FROM videos ORDER BY path"):
                path = row["path"]
                tags_out[path] = sqlite_json_load(row["tags_json"], [])
                scores_out[path] = sqlite_json_load(row["scores_json"], {})
                embeddings_out[path] = sqlite_json_load(row["embedding_json"], [])
                metadata_out[path] = sqlite_json_load(row["metadata_json"], {})
                rows[path] = (_digest(row["tags_json"], row["scores_json"], row["metadata_json"]),
                              embeddings_out[path], _digest(row["embedding_json"]))
            with _save_lock:
                _saved.db_file, _saved.rows = _cfg["DB_FILE"], rows
                _saved.ids, _saved.hashes = set(ids), set(hashes)
            return {
                "ids": ids,
                "hashes": hashes,
                "tags": tags_out,
                "scores": scores_out,
                "embeddings": embeddings_out,
                "metadata": metadata_out,
            }
    except Exception as e:
        logger.exception("Failed to load SQLite state; using JSON fallback: %s", e)
        return default_state


class _SavedState:
    """What the database already holds, so a save writes only what changed.

    `rows` is {path: (digest of the small columns, embedding object, digest of its JSON)}. Embeddings are
    replaced, never changed in place, so the same object means the same content and its long JSON
    isn't built again. Filled by load_state_from_sqlite, updated after each commit, guarded by _save_lock.
    """

    def __init__(self):
        self.forget()

    def forget(self):
        self.db_file = None
        self.rows = {}
        self.ids = None
        self.hashes = None


_saved = _SavedState()
# One save at a time, each with the newest state. Always taken before sqlite_lock, never after.
_save_lock = Lock()
_snapshot_lock = Lock()
_snapshot_due = False


def _digest(*texts):
    h = hashlib.blake2b(digest_size=16)
    for text in texts:
        h.update((text or "").encode("utf-8", "surrogatepass") + b"\0")
    return h.digest()


def _save_set(conn, table, items, before, row, columns):
    """Bring a one-value-per-row table up to date; only additions when nothing was removed."""
    if before is None or before - items:
        conn.execute(f"DELETE FROM {table}")
        before = set()
    marks = ", ".join("?" for _ in columns)
    conn.executemany(f"INSERT OR REPLACE INTO {table}({', '.join(columns)}) VALUES ({marks})",
                     [row(item) for item in items - before])


def persist_state_to_sqlite(ids, hashes, tag_map, score_map, embedding_map, metadata_map):
    """Persist the in-memory library index to SQLite transactionally.

    Only new and changed videos are written. Only the six columns owned by the in-memory maps are
    set, so per-row columns written elsewhere (ai_signals, audio_language) survive. Rows whose path
    is no longer in tag_map are deleted.

    Safe to run in a thread while the state changes: it works on copies, which it takes after
    waiting for its turn, so a save never writes older state over a newer save.
    """
    with _save_lock:
        if _saved.db_file != _cfg["DB_FILE"]:
            _saved.forget()
        ids, hashes = set(ids), {str(item) for item in set(hashes) if str(item)}
        tag_map, score_map = dict(tag_map), dict(score_map)
        embedding_map, metadata_map = dict(embedding_map), dict(metadata_map)
        updated_at = _cfg["now_stamp"]()
        small_only, full, rows = [], [], {}
        for path in sorted(tag_map):
            small = (json.dumps(tag_map[path]), json.dumps(score_map.get(path, {})),
                     json.dumps(metadata_map.get(path, {})))
            digest = _digest(*small)
            embedding = embedding_map.get(path, [])
            old = _saved.rows.get(path)
            if old and old[1] is embedding:
                embedding_json, embedding_digest = None, old[2]
            else:
                embedding_json = json.dumps(embedding)
                embedding_digest = _digest(embedding_json)
            rows[path] = (digest, embedding, embedding_digest)
            if old is None or old[2] != embedding_digest:
                full.append((path, *small, embedding_json, updated_at))
            elif old[0] != digest:
                small_only.append((*small, updated_at, path))
        with sqlite_lock:
            with closing(sqlite_connect()) as conn, conn:
                conn.execute("BEGIN")
                _save_set(conn, "message_ids", ids, _saved.ids,
                          lambda item: (str(item), json.dumps(item)), ("message_id", "value_json"))
                _save_set(conn, "content_hashes", hashes, _saved.hashes, lambda item: (item,), ("hash",))
                in_db = {row["path"] for row in conn.execute("SELECT path FROM videos")}
                conn.executemany("DELETE FROM videos WHERE path = ?", [(path,) for path in in_db - rows.keys()])
                # Rows that something else removed from the database are written again.
                known = {row[0] for row in full}
                full += [(path, json.dumps(tag_map[path]), json.dumps(score_map.get(path, {})),
                          json.dumps(metadata_map.get(path, {})), json.dumps(embedding_map.get(path, [])), updated_at)
                         for path in rows.keys() - in_db - known]
                conn.executemany(
                    "UPDATE videos SET tags_json = ?, scores_json = ?, metadata_json = ?, updated_at = ? WHERE path = ?",
                    small_only,
                )
                # Not INSERT OR REPLACE: REPLACE deletes the old row, so unlisted columns reset to NULL.
                conn.executemany(
                    """
                    INSERT INTO videos(path, tags_json, scores_json, metadata_json, embedding_json, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(path) DO UPDATE SET
                        tags_json = excluded.tags_json,
                        scores_json = excluded.scores_json,
                        embedding_json = excluded.embedding_json,
                        metadata_json = excluded.metadata_json,
                        updated_at = excluded.updated_at
                    """,
                    full,
                )
                # Per-row values saved before the video's row existed (see _save_row_column).
                flushed = [p for p in _pending_row_columns if p in rows]
                for path in flushed:
                    for column, value in _pending_row_columns[path].items():
                        conn.execute(f"UPDATE videos SET {column} = ? WHERE path = ?", (value, path))
                conn.execute("INSERT OR REPLACE INTO app_meta(key, value) VALUES (?, ?)", ("updated_at",
                updated_at))
                conn.execute("INSERT OR REPLACE INTO app_meta(key, value) VALUES (?, ?)", ("backend", "sqlite"))
            for path in flushed:
                _pending_row_columns.pop(path, None)
        _saved.db_file, _saved.rows, _saved.ids, _saved.hashes = _cfg["DB_FILE"], rows, ids, hashes


def save_state():
    """Persist the current in-memory state to SQLite. The JSON copy follows later: write_due_snapshot."""
    global _snapshot_due
    persist_state_to_sqlite(state_ids, state_hashes, tags, scores_store, embeddings_store, metadata_store)
    _snapshot_due = True


# {path: {column: value}} for per-row columns saved before the video's row existed.
# fused_tag() runs NudeNet (save_ai_signals) before a new video is added to `tags`
# and saved, so the UPDATE would match nothing. The value waits here and is written
# by the first persist_state_to_sqlite that includes the path. In memory only: a
# restart before that save loses it, the same as the rest of the unsaved video.
# Guarded by sqlite_lock.
_pending_row_columns: dict = {}
_ROW_COLUMNS = ("ai_signals", "audio_language")


def _save_row_column(rel_path, column, value):
    """Set one per-row column, or hold it until the row exists."""
    if column not in _ROW_COLUMNS:
        raise ValueError(f"not a per-row column: {column}")
    path = str(rel_path)
    with sqlite_lock:
        with sqlite_connect() as conn:
            cur = conn.execute(f"UPDATE videos SET {column} = ? WHERE path = ?", (value, path))
            conn.commit()
        if cur.rowcount:
            pending = _pending_row_columns.get(path)
            if pending:
                pending.pop(column, None)
                if not pending:
                    _pending_row_columns.pop(path, None)
        else:
            _pending_row_columns.setdefault(path, {})[column] = value


def _pending_row_value(rel_path, column):
    """(found, value) for a value still waiting for its row."""
    with sqlite_lock:
        pending = _pending_row_columns.get(str(rel_path)) or {}
        if column in pending:
            return True, pending[column]
    return False, None


def save_ai_signals(rel_path, signals):
    """Write the ai_signals JSON for a single video row.
    Called by the pipeline after NudeNet classification, which for a new video is
    before its row exists; see _pending_row_columns.
    signals is a dict or None; None clears the column.
    """
    value = json.dumps(signals) if signals is not None else None
    _save_row_column(rel_path, "ai_signals", value)


def get_ai_signals(rel_path):
    """Return the ai_signals dict for a video, or None if not yet classified."""
    found, value = _pending_row_value(rel_path, "ai_signals")
    if found:
        return json.loads(value) if value else None
    try:
        with sqlite_connect() as conn:
            row = conn.execute("SELECT ai_signals FROM videos WHERE path = ?", (str(rel_path),)).fetchone()
            if row and row["ai_signals"]:
                return json.loads(row["ai_signals"])
    except Exception:
        pass
    return None


def save_audio_language(rel_path, language):
    """Write the ISO 639-1 audio_language for a single video row.
    Called after Whisper transcription. Empty string clears the column to NULL.
    """
    value = str(language).strip() or None
    _save_row_column(rel_path, "audio_language", value)


def get_audio_language(rel_path):
    """Return the stored audio_language code for a video, or None."""
    found, value = _pending_row_value(rel_path, "audio_language")
    if found:
        return value
    try:
        with sqlite_connect() as conn:
            row = conn.execute(
                "SELECT audio_language FROM videos WHERE path = ?", (str(rel_path),)
            ).fetchone()
            if row:
                return row["audio_language"]
    except Exception:
        pass
    return None


# ── label_source helpers ──────────────────────────────────────────────────────

# bulk_* are the same decisions made on many videos at once (Review Studio batch actions);
# learning counts them at a reduced weight (AI Tag Studio spec, learning-model.md).
VALID_LABEL_SOURCES = {"ai_inferred", "user_confirmed", "user_corrected", "user_added",
                       "bulk_confirmed", "bulk_corrected", "bulk_added"}


def write_tag_label(rel_path, tag, label_source):
    """Upsert a single (path, tag) row in video_tag_labels."""
    if label_source not in VALID_LABEL_SOURCES:
        label_source = "ai_inferred"
    with sqlite_lock:
        with sqlite_connect() as conn:
            conn.execute(
                """
                INSERT INTO video_tag_labels (path, tag, label_source, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(path, tag) DO UPDATE SET
                    label_source = excluded.label_source,
                    created_at   = excluded.created_at
                """,
                (str(rel_path), str(tag), label_source, _cfg["now_stamp"]()),
            )
            conn.commit()


def write_ai_tag_labels(rel_path, tag_list):
    """Write ai_inferred label rows for a list of tags assigned by the AI pipeline."""
    ts = _cfg["now_stamp"]()
    rows = [(str(rel_path), str(t), "ai_inferred", ts) for t in tag_list]
    with sqlite_lock:
        with sqlite_connect() as conn:
            conn.executemany(
                """
                INSERT INTO video_tag_labels (path, tag, label_source, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(path, tag) DO NOTHING
                """,
                rows,
            )
            conn.commit()


def get_tag_labels(rel_path):
    """Return {tag: label_source} for a video. Tags not in the table are not returned."""
    try:
        with sqlite_connect() as conn:
            rows = conn.execute(
                "SELECT tag, label_source FROM video_tag_labels WHERE path = ?",
                (str(rel_path),),
            ).fetchall()
            return {r["tag"]: r["label_source"] for r in rows}
    except Exception:
        return {}


def migrate_legacy_tag_labels(rel_path, label_source="ai_inferred", tag_map=None):
    """Write label rows for all tags on a video that lack one. Used by the migration tool.
    tag_map defaults to the module-level tags dict (AD-1 compliant when called from within
    this module); callers may pass an explicit dict for testing or future state.py use.
    """
    if tag_map is None:
        tag_map = tags
    existing = get_tag_labels(rel_path)
    video_tags = tag_map.get(str(rel_path), [])
    new_rows = [
        (str(rel_path), str(t), label_source, _cfg["now_stamp"]())
        for t in video_tags
        if t not in existing
    ]
    if not new_rows:
        return 0
    with sqlite_lock:
        with sqlite_connect() as conn:
            conn.executemany(
                """
                INSERT INTO video_tag_labels (path, tag, label_source, created_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(path, tag) DO NOTHING
                """,
                new_rows,
            )
            conn.commit()
    return len(new_rows)


# ── Raw scores and learned models (AI Tag Studio phase 3) ─────────────────────

def load_raw_scores():
    out = {}
    try:
        with sqlite_connect() as conn:
            for row in conn.execute("SELECT path, entry_json FROM video_raw_scores"):
                entry = sqlite_json_load(row["entry_json"], None)
                if isinstance(entry, dict):
                    out[row["path"]] = entry
    except Exception:
        logger.warning("Could not load raw scores", exc_info=True)
    return out


def save_raw_scores(rel_path, entry):
    """Store a video's raw score entry, in memory and in SQLite."""
    rel_path = str(rel_path)
    raw_scores_store[rel_path] = entry
    with sqlite_lock:
        with sqlite_connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO video_raw_scores(path, entry_json, updated_at) VALUES (?, ?, ?)",
                (rel_path, json.dumps(entry), _cfg["now_stamp"]()),
            )
            conn.commit()


def delete_raw_scores(rel_path):
    rel_path = str(rel_path)
    raw_scores_store.pop(rel_path, None)
    with sqlite_lock:
        with sqlite_connect() as conn:
            conn.execute("DELETE FROM video_raw_scores WHERE path = ?", (rel_path,))
            conn.commit()


def rename_raw_scores(old_path, new_path):
    old_path, new_path = str(old_path), str(new_path)
    entry = raw_scores_store.pop(old_path, None)
    with sqlite_lock:
        with sqlite_connect() as conn:
            conn.execute("DELETE FROM video_raw_scores WHERE path = ?", (old_path,))
            if entry is not None:
                conn.execute(
                    "INSERT OR REPLACE INTO video_raw_scores(path, entry_json, updated_at) VALUES (?, ?, ?)",
                    (new_path, json.dumps(entry), _cfg["now_stamp"]()),
                )
            conn.commit()
    if entry is not None:
        raw_scores_store[new_path] = entry


def update_raw_scores_bulk(entries):
    """Write several raw entries in one transaction (weight re-apply)."""
    ts = _cfg["now_stamp"]()
    with sqlite_lock:
        with sqlite_connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO video_raw_scores(path, entry_json, updated_at) VALUES (?, ?, ?)",
                [(str(p), json.dumps(e), ts) for p, e in entries.items()],
            )
            conn.commit()
    raw_scores_store.update(entries)


def load_learned_models():
    """{tag: model dict} from the last retrain."""
    out = {}
    try:
        with sqlite_connect() as conn:
            for row in conn.execute("SELECT tag, model_json FROM learned_tag_models"):
                model = sqlite_json_load(row["model_json"], None)
                if isinstance(model, dict):
                    out[row["tag"]] = model
    except Exception:
        logger.warning("Could not load learned tag models", exc_info=True)
    return out


def replace_learned_models(models, version, trained_at):
    """Replace every stored model with this retrain's models, in one transaction."""
    with sqlite_lock:
        with sqlite_connect() as conn:
            conn.execute("BEGIN")
            conn.execute("DELETE FROM learned_tag_models")
            conn.executemany(
                "INSERT INTO learned_tag_models(tag, version, model_json, trained_at) VALUES (?, ?, ?, ?)",
                [(str(tag), int(version), json.dumps(model), str(trained_at)) for tag, model in models.items()],
            )
            conn.commit()


PROPOSAL_COLUMNS = ("id", "path", "tag", "direction", "score", "prompt_score", "learned_score",
                    "model_version", "created_at", "status", "decided_at", "decided_by")


def replace_pending_proposals(proposals, version, created_at):
    """Drop every pending proposal (older model versions included) and store this retrain's."""
    with sqlite_lock:
        with sqlite_connect() as conn:
            conn.execute("BEGIN")
            conn.execute("DELETE FROM tag_proposals WHERE status = 'pending'")
            conn.executemany(
                "INSERT INTO tag_proposals(path, tag, direction, score, prompt_score, learned_score, "
                "model_version, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(str(p["path"]), str(p["tag"]), str(p["direction"]), float(p["score"]),
                  float(p["prompt_score"]), float(p["learned_score"]), int(version), str(created_at))
                 for p in proposals],
            )
            conn.commit()


def list_proposals(status="pending", ids=None):
    """Proposals with this status, optionally only these ids, oldest first."""
    sql = f"SELECT {', '.join(PROPOSAL_COLUMNS)} FROM tag_proposals WHERE status = ?"
    params = [status]
    if ids is not None:
        ids = [int(i) for i in ids]
        if not ids:
            return []
        sql += f" AND id IN ({', '.join('?' for _ in ids)})"
        params += ids
    with sqlite_connect() as conn:
        rows = conn.execute(sql + " ORDER BY tag, direction, id", params).fetchall()
    return [dict(r) for r in rows]


def set_proposal_status(decisions, decided_by, decided_at):
    """decisions: {id: status}. Only pending rows change. Returns the number changed."""
    changed = 0
    with sqlite_lock:
        with sqlite_connect() as conn:
            for proposal_id, status in decisions.items():
                cur = conn.execute(
                    "UPDATE tag_proposals SET status = ?, decided_at = ?, decided_by = ? "
                    "WHERE id = ? AND status = 'pending'",
                    (str(status), str(decided_at), str(decided_by), int(proposal_id)),
                )
                changed += cur.rowcount
            conn.commit()
    return changed


def write_legacy_state_snapshot(ids, hashes, tag_map, score_map, embedding_map, metadata_map):
    """Write a JSON snapshot for backups, diagnostics, and rollback tools.

    One entry at a time: turning a large library into one string would stop every other thread meanwhile.
    """
    path = _cfg["STATE_FILE"]
    head = {"backend": "sqlite", "database_file": _cfg["DB_FILE"], "snapshot_created_at": _cfg["now_stamp"](),
            "ids": list(ids), "hashes": list(hashes)}
    maps = {"tags": dict(tag_map), "scores": dict(score_map), "embeddings": dict(embedding_map),
            "metadata": dict(metadata_map)}
    with _snapshot_lock:
        _cfg["ensure_directory"](os.path.dirname(path))
        tmp_path = f"{path}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(json.dumps(head)[:-1])
            for name, values in maps.items():
                f.write(f',\n"{name}": {{')
                for i, (key, value) in enumerate(values.items()):
                    f.write((",\n" if i else "\n") + json.dumps(str(key)) + ": " + json.dumps(value))
                f.write("}")
            f.write("}\n")
        os.replace(tmp_path, path)


def write_due_snapshot():
    """Bring state.json up to date if the library was saved since the last time. Returns True if written.

    Far slower than a save on a large library, so it runs hourly in a thread and before a backup.
    """
    global _snapshot_due
    if not _snapshot_due:
        return False
    _snapshot_due = False
    try:
        write_legacy_state_snapshot(state_ids, state_hashes, tags, scores_store, embeddings_store, metadata_store)
    except BaseException:
        _snapshot_due = True
        raise
    return True


def sqlite_backend_info():
    info = {
        "backend": "sqlite",
        "database_file": _cfg["DB_FILE"],
        "exists": os.path.exists(_cfg["DB_FILE"]),
        "size": os.path.getsize(_cfg["DB_FILE"]) if os.path.exists(_cfg["DB_FILE"]) else 0,
        "size_human": _cfg["format_bytes"](os.path.getsize(_cfg["DB_FILE"])) if os.path.exists(_cfg["DB_FILE"]) else "0 B",
        "videos": 0,
        "message_ids": 0,
        "content_hashes": 0,
        "schema_version": SQLITE_SCHEMA_VERSION,
    }
    try:
        with sqlite_connect() as conn:
            info["videos"] = int(conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0] or 0)
            info["message_ids"] = int(conn.execute("SELECT COUNT(*) FROM message_ids").fetchone()[0] or 0)
            info["content_hashes"] = int(conn.execute("SELECT COUNT(*) FROM content_hashes").fetchone()[0] or 0)
            row = conn.execute("SELECT value FROM app_meta WHERE key='updated_at'").fetchone()
            info["updated_at"] = row["value"] if row else ""
    except Exception as e:
        info["error"] = str(e)
    return info


# ── Tag-suggestion helpers (AD-3: moves raw SQL out of route handlers) ────────

def suggest_tag(tag, suggested_by, video_path, now_stamp_fn=None):
    """Insert a pending tag suggestion. Returns (already_pending: bool)."""
    ts = (now_stamp_fn or _cfg["now_stamp"])()
    with sqlite_lock:
        with sqlite_connect() as conn:
            existing = conn.execute(
                "SELECT id FROM tag_suggestions WHERE LOWER(tag)=LOWER(?) AND status='pending'",
                (tag,),
            ).fetchone()
            if existing:
                return True  # already pending
            conn.execute(
                "INSERT INTO tag_suggestions (tag, suggested_by, video_path, created_at, status) VALUES (?,?,?,?,?)",
                (tag, suggested_by, video_path, ts, "pending"),
            )
            conn.commit()
    return False


def list_suggestions(status="pending"):
    """Return pending (or filtered) tag suggestions as a list of dicts."""
    with sqlite_connect() as conn:
        rows = conn.execute(
            "SELECT id, tag, suggested_by, video_path, created_at, status FROM tag_suggestions WHERE status=? ORDER BY id DESC",
            (status,),
        ).fetchall()
    return [dict(r) for r in rows]


def get_suggestion(suggestion_id):
    """Fetch a single tag suggestion by id. Returns a dict or None."""
    with sqlite_connect() as conn:
        row = conn.execute(
            "SELECT * FROM tag_suggestions WHERE id=? AND status='pending'",
            (suggestion_id,),
        ).fetchone()
    return dict(row) if row else None


def set_suggestion_status(suggestion_id, status):
    """Update the status of a tag suggestion. Returns rowcount (0 if not found)."""
    with sqlite_lock:
        with sqlite_connect() as conn:
            result = conn.execute(
                "UPDATE tag_suggestions SET status=? WHERE id=? AND status='pending'",
                (status, suggestion_id),
            )
            conn.commit()
            return result.rowcount


def export_tag_labels(label_source_filter=None):
    """Return all video_tag_labels rows, optionally filtered by label_source."""
    with sqlite_connect() as conn:
        if label_source_filter:
            rows = conn.execute(
                "SELECT path, tag, label_source, created_at FROM video_tag_labels WHERE label_source=? ORDER BY path, tag",
                (label_source_filter,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT path, tag, label_source, created_at FROM video_tag_labels ORDER BY path, tag"
            ).fetchall()
    return [dict(r) for r in rows]


# ── Audit log helpers ────────────────────────────────────────────────────────

def append_audit_log(actor, action, detail=""):
    """Insert one row into audit_log. Best-effort: logs a warning on failure, never raises.

    Args:
        actor:  username of the authenticated user, or "system" for background actions.
        action: short dot-namespaced identifier, e.g. "user.create", "backup.restore".
        detail: human-readable one-line summary (≤ 240 chars). No passwords or tokens.
    """
    try:
        ts = _cfg["now_stamp"]()
        detail_safe = str(detail or "")[:240]
        with sqlite_lock:
            with sqlite_connect() as conn:
                conn.execute(
                    "INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?, ?, ?, ?)",
                    (str(actor or "system"), str(action or ""), detail_safe, ts),
                )
                conn.commit()
    except Exception:
        logger.warning("audit_log write failed for action=%s actor=%s", action, actor, exc_info=True)


def get_audit_log(limit=200):
    """Return audit log entries newest-first, up to `limit` rows (clamped 1–1000)."""
    limit = max(1, min(int(limit), 1000))
    try:
        with sqlite_connect() as conn:
            rows = conn.execute(
                "SELECT id, actor, action, detail, created_at FROM audit_log ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        logger.warning("audit_log read failed", exc_info=True)
        return []


def copy_database(path):
    """Write a complete copy of the database to `path`. Copying the file itself would miss the newest
    changes: SQLite keeps those in telesaved.db-wal until it has enough of them."""
    with sqlite_lock, closing(sqlite_connect()) as current, closing(sqlite3.connect(path)) as copy:
        current.backup(copy)
        copy.execute("PRAGMA journal_mode=DELETE")


def replace_database(path):
    """Put the database at `path` in place of the current one, but keep the audit log.

    The log then holds the entries of both, each once. `path` is changed first, so a file that isn't
    a usable database raises before anything happens to the current one. SQLite's own copy is safe
    while other connections are open; replacing the file isn't.
    """
    def entries(conn):
        return [tuple(row) for row in conn.execute("SELECT created_at, actor, action, detail FROM audit_log ORDER BY id")]

    with _save_lock, sqlite_lock, closing(sqlite3.connect(path)) as new, closing(sqlite_connect()) as current:
        new.execute("PRAGMA journal_mode=DELETE")
        new.execute(AUDIT_LOG_TABLE)
        log = entries(current)
        only_in_new = list((Counter(entries(new)) - Counter(log)).elements())
        if only_in_new:
            log = sorted(only_in_new + log, key=lambda entry: entry[0])
        new.execute("DELETE FROM audit_log")
        new.executemany("INSERT INTO audit_log (created_at, actor, action, detail) VALUES (?, ?, ?, ?)", log)
        new.commit()
        _saved.forget()
        new.backup(current)


# ── Startup / restore ─────────────────────────────────────────────────────────

def _bind(cfg: dict):
    """Initialise the state module.

    cfg must contain:
        DB_FILE, STATE_FILE, BASE_PATH,
        load_json, save_json, now_stamp, format_bytes, ensure_directory

    Idempotent: calling _bind() a second time (e.g. in tests) resets state.
    """
    _cfg.clear()
    _cfg.update(cfg)
    init_sqlite_db()
    legacy = _cfg["load_json"](
        _cfg["STATE_FILE"],
        {"ids": [], "hashes": [], "tags": {}, "scores": {}, "embeddings": {}, "metadata": {}},
    )
    if not sqlite_state_has_data() and legacy.get("tags"):
        logger.info("Migrating legacy JSON state to SQLite database: %s", _cfg["DB_FILE"])
        persist_state_to_sqlite(
            legacy.get("ids", []),
            legacy.get("hashes", []),
            legacy.get("tags", {}),
            legacy.get("scores", {}),
            legacy.get("embeddings", {}),
            legacy.get("metadata", {}),
        )
    loaded = load_state_from_sqlite(legacy)
    _populate_globals(loaded)


def _rebind(loaded_state: dict):
    """Reset in-memory state from a pre-loaded dict (used by backup restore).

    Does NOT re-run init_sqlite_db() or legacy migration — the caller is responsible
    for having loaded a fresh state from the restored SQLite database.
    """
    loaded_state.setdefault("ids", [])
    loaded_state.setdefault("hashes", [])
    loaded_state.setdefault("tags", {})
    loaded_state.setdefault("scores", {})
    loaded_state.setdefault("embeddings", {})
    loaded_state.setdefault("metadata", {})
    _populate_globals(loaded_state)


def _populate_globals(loaded: dict):
    """Populate the six module-level globals in-place from a loaded state dict.

    Uses .clear() + .update() so alias references held by app.py continue to
    point to the same dict/set objects (not replaced by a new object).
    """
    state_ids.clear()
    state_ids.update(loaded.get("ids", []))
    state_hashes.clear()
    state_hashes.update(loaded.get("hashes", []))
    tags.clear()
    tags.update(loaded.get("tags", {}))
    scores_store.clear()
    scores_store.update(loaded.get("scores", {}))
    embeddings_store.clear()
    embeddings_store.update(loaded.get("embeddings", {}))
    metadata_store.clear()
    metadata_store.update(loaded.get("metadata", {}))
    # Raw scores aren't part of the state dict; they come straight from their table.
    raw_scores_store.clear()
    raw_scores_store.update(load_raw_scores())
