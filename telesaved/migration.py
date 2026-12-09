# telesaved/migration.py — move a TeleSaved library to a new server
#
# A migration bundle is one folder that holds everything a library needs:
#
#   manifest.json            what is in the bundle, with a size and SHA-256 for every file
#   data/telesaved.db        the SQLite store (videos, tags, scores, embeddings, metadata,
#                            transcripts, labels, raw scores, learned models, suggestions, audit log)
#   data/settings.json       tag weights, thresholds, prompts, sources, collections, rules ...
#   data/feedback.json       manual tag overrides
#   data/tag_mappings.json
#   data/trash_index.json
#   data/accounts.json       TeleSaved users, groups and source access (no LDAP/OIDC secrets)
#   media/library/<path>     every indexed video, at its library path
#   media/<derived dir>/...  thumbs, previews, scenes, audio, frames, Telegram sidecars, trash
#
# Videos are keyed by their library path everywhere, so a video and its data stay together as
# long as the file lands at the same path under the new server's download directory.
#
# Identity differences between the servers are handled here:
#   * TeleSaved usernames: --map-user OLD=NEW moves a person's source access to their new name.
#   * Telegram account: every Telegram item is stamped with the account it came from. The new
#     server compares accounts when it first connects (app.reconcile_migrated_telegram_account).
#   * File ownership: imported files are given to the service user.
#
# Standalone on purpose (stdlib only, no app.py import): it runs with the service stopped, from
# the telesaved-migrate helper, and tests drive two "servers" side by side in temp folders.

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import zipfile
from contextlib import contextmanager
from datetime import datetime

from telesaved.auth import normalize_username
from telesaved.state import SQLITE_SCHEMA_VERSION

BUNDLE_FORMAT = "telesaved-migration"
BUNDLE_VERSION = 1
MANIFEST_NAME = "manifest.json"
INCOMPLETE_MARKER = ".incomplete"
DEFAULT_BASE_PATH = "/mnt/rda1/.vault/telesaved"
SERVICE_USER = "telesaved"

# Folders under BASE_PATH that hold files derived from, or belonging to, library videos.
DERIVED_DIRS = ("thumbs", "previews", "scenes", "audio", "frames", "telegram_metadata", "trash")
# JSON data files under BASE_PATH that travel with the library.
DATA_FILES = ("settings.json", "feedback.json", "tag_mappings.json")
# Every table column that holds a library path.
VIDEO_PATH_COLUMNS = (("videos", "path"), ("video_tag_labels", "path"),
                      ("video_raw_scores", "path"), ("tag_suggestions", "video_path"),
                      ("tag_proposals", "path"))
CHUNK = 1024 * 1024
SAMPLE = 20


class MigrationError(Exception):
    """A migration step refused to run; nothing it would change has been changed."""


def now_stamp():
    return datetime.now().isoformat(timespec="seconds")


def _stamp_for_filename():
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def _read_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default
    except Exception as e:
        raise MigrationError(f"Cannot read {path}: {e}") from e


def _write_json(path, data, private=False):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    if private:
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _within(path, root):
    path = os.path.abspath(path)
    root = os.path.abspath(root)
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def format_bytes(num):
    num = float(num or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if num < 1024 or unit == "TB":
            return f"{num:.1f} {unit}"
        num /= 1024
    return f"{num:.1f} TB"


# ── Telegram identity helpers (also used by app.py and sources.py at runtime) ────────────────

def is_channel_message_key(message_key):
    """True for a "peer:id" key from a channel or supergroup.

    Channel message ids are the same for every Telegram account. Saved Messages, private chats
    and basic groups number messages per account, so their ids mean nothing on another account.
    """
    key = str(message_key or "")
    return ":" in key and key.split(":", 1)[0].startswith("-100")


def split_message_ids(ids):
    """Split seen-message ids into (kept, dropped) for a library moving to another account.

    Kept: channel keys, which still identify the same posts. Dropped: everything else,
    including legacy bare ids, which could make the new account skip unrelated messages.
    Content hashes still stop a video already in the library from being downloaded twice.
    """
    kept, dropped = [], []
    for item in ids or []:
        (kept if is_channel_message_key(item) else dropped).append(item)
    return kept, dropped


def item_fetchable_by_account(meta, current_account):
    """True when current_account can fetch this item's Telegram message again."""
    meta = meta or {}
    origin = str(meta.get("telegram_account_id") or "")
    current = str(current_account or "")
    if not origin or not current or origin == current:
        return True
    return is_channel_message_key(meta.get("message_key"))


# ── Server layout ─────────────────────────────────────────────────────────────────────────────

class Server:
    """Where one TeleSaved installation keeps its files (mirrors app.py's path setup)."""

    def __init__(self, app_dir, base_path=None):
        self.app_dir = os.path.abspath(app_dir)
        cfg = _read_json(os.path.join(self.app_dir, "config.json"), {})
        cfg = cfg if isinstance(cfg, dict) else {}
        base = (str(base_path or "").strip()
                or str(cfg.get("base_path") or "").strip()
                or os.environ.get("TELESAVED_BASE_PATH", "").strip()
                or DEFAULT_BASE_PATH)
        self.base_path = os.path.abspath(base)
        self.db_file = os.path.join(self.base_path, "telesaved.db")
        self.settings_file = os.path.join(self.base_path, "settings.json")
        self.auth_file = os.path.join(self.base_path, "auth.json")
        self.state_file = os.path.join(self.base_path, "state.json")
        self.trash_index_file = os.path.join(self.base_path, "trash", "trash_index.json")
        self.backup_dir = os.path.join(self.base_path, "backups")
        self.config_file = os.path.join(self.app_dir, "config.json")
        # Telethon's SQLite session for TelegramClient(APP_DIR/telesaved_session).
        self.session_file = os.path.join(self.app_dir, "telesaved_session.session")

    def settings(self):
        data = _read_json(self.settings_file, {})
        return data if isinstance(data, dict) else {}

    @property
    def download_dir(self):
        return os.path.abspath(self.settings().get("download_directory") or self.base_path)

    def candidate_roots(self):
        """Same roots app.candidate_storage_roots() searches for an indexed file."""
        out = []
        for root in (self.download_dir, self.base_path):
            parent = os.path.dirname(os.path.abspath(root))
            for item in (root, parent, os.path.dirname(parent)):
                item = os.path.abspath(item)
                if item not in out:
                    out.append(item)
        return out

    def find_video(self, key):
        for root in self.candidate_roots():
            candidate = os.path.abspath(os.path.join(root, key))
            if _within(candidate, root) and os.path.isfile(candidate):
                return candidate
        return None

    def app_version(self):
        try:
            with open(os.path.join(self.app_dir, "app.py"), "r", encoding="utf-8") as f:
                match = re.search(r'^APP_VERSION\s*=\s*"([^"]+)"', f.read(), re.M)
            return match.group(1) if match else ""
        except OSError:
            return ""


@contextmanager
def _connect(path):
    """Connection that commits on success and is always closed (sqlite3's own `with` only commits,
    and an open handle would stop the file being replaced)."""
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _table_exists(conn, table):
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _count(conn, table, where="", params=()):
    if not _table_exists(conn, table):
        return 0
    return int(conn.execute(f"SELECT COUNT(*) FROM {table} {where}", params).fetchone()[0] or 0)


def _app_meta(conn, key):
    if not _table_exists(conn, "app_meta"):
        return ""
    row = conn.execute("SELECT value FROM app_meta WHERE key=?", (key,)).fetchone()
    return str(row["value"]) if row else ""


def _unsafe_key(key):
    key = str(key or "")
    parts = key.replace("\\", "/").split("/")
    return os.path.isabs(key) or key.startswith(("/", "\\")) or ".." in parts or not key.strip()


def _telegram_account(conn):
    """(account_id, how_known) for the Telegram account this library was downloaded with."""
    recorded = _app_meta(conn, "telegram_account_id")
    if recorded:
        return recorded, "recorded"
    # Saved Messages keys are "<own user id>:<message id>", so they name the account.
    peers = set()
    for row in conn.execute("SELECT metadata_json FROM videos"):
        try:
            meta = json.loads(row["metadata_json"] or "{}")
        except Exception:
            continue
        key = str(meta.get("message_key") or "")
        if meta.get("source_ref") == "me" and ":" in key and key.split(":", 1)[0].isdigit():
            peers.add(key.split(":", 1)[0])
    if len(peers) == 1:
        return peers.pop(), "derived from Saved Messages"
    return "", "unknown"


def _walk_files(root):
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in sorted(filenames):
            yield os.path.join(dirpath, name)


def _derived_files(server):
    """(bundle_path, abs_path) for every file in the derived folders, except the trash index."""
    for folder in DERIVED_DIRS:
        root = os.path.join(server.base_path, folder)
        if not os.path.isdir(root):
            continue
        for abs_path in _walk_files(root):
            if os.path.abspath(abs_path) == os.path.abspath(server.trash_index_file):
                continue
            if abs_path.endswith((".part", ".tmp")):
                continue
            rel = os.path.relpath(abs_path, server.base_path).replace(os.sep, "/")
            yield rel, abs_path


def _free_space(path):
    probe = os.path.abspath(path)
    while not os.path.exists(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return None
        probe = parent
    return shutil.disk_usage(probe).free


# ── Check ─────────────────────────────────────────────────────────────────────────────────────

def check_server(server, out_dir=None):
    """Report what a migration would carry and anything that would block it or lose data."""
    if not os.path.isfile(server.db_file):
        raise MigrationError(f"No TeleSaved database at {server.db_file}")
    with _connect(server.db_file) as conn:
        keys = [row["path"] for row in conn.execute("SELECT path FROM videos ORDER BY path")]
        transcripts = 0
        telegram_items = 0
        for row in conn.execute("SELECT metadata_json FROM videos"):
            try:
                meta = json.loads(row["metadata_json"] or "{}")
            except Exception:
                meta = {}
            transcripts += 1 if str(meta.get("transcript_text") or "").strip() else 0
            telegram_items += 1 if meta.get("message_id") not in (None, "") else 0
        account, account_source = _telegram_account(conn)
        counts = {
            "videos": len(keys),
            "transcripts": transcripts,
            "telegram_items": telegram_items,
            "person_labels": _count(conn, "video_tag_labels", "WHERE label_source != 'ai_inferred'"),
            "ai_labels": _count(conn, "video_tag_labels", "WHERE label_source = 'ai_inferred'"),
            "raw_scores": _count(conn, "video_raw_scores"),
            "learned_models": _count(conn, "learned_tag_models"),
            "pending_suggestions": _count(conn, "tag_suggestions", "WHERE status='pending'"),
            "audit_rows": _count(conn, "audit_log"),
            "seen_messages": _count(conn, "message_ids"),
            "schema_version": _app_meta(conn, "schema_version") or str(SQLITE_SCHEMA_VERSION),
        }
    unsafe, missing = [], []
    video_bytes = 0
    for key in keys:
        if _unsafe_key(key):
            unsafe.append(key)
            continue
        found = server.find_video(key)
        if found:
            video_bytes += os.path.getsize(found)
        else:
            missing.append(key)
    derived_bytes = 0
    derived_files = 0
    for _rel, abs_path in _derived_files(server):
        derived_files += 1
        derived_bytes += os.path.getsize(abs_path)
    trash = _read_json(server.trash_index_file, {"items": []}) or {}
    auth = _read_json(server.auth_file, {}) or {}
    counts.update({
        "video_files": len(keys) - len(unsafe) - len(missing),
        "derived_files": derived_files,
        "trash_items": len(trash.get("items") or []),
        "users": len(auth.get("users") or {}),
    })
    total_bytes = video_bytes + derived_bytes + os.path.getsize(server.db_file)
    issues = []
    if unsafe:
        issues.append({"level": "blocking", "code": "absolute_paths",
                       "message": f"{len(unsafe)} videos are indexed by an absolute or unsafe path, so they "
                                  "can't be placed on the new server. Export with --skip-absolute to leave "
                                  "them out (they are listed in the report).",
                       "paths": unsafe[:SAMPLE]})
    if missing:
        issues.append({"level": "warning", "code": "missing_files",
                       "message": f"{len(missing)} indexed videos have no file on disk. Their data moves, "
                                  "but they stay missing on the new server.",
                       "paths": missing[:SAMPLE]})
    if counts["telegram_items"] and not account:
        issues.append({"level": "warning", "code": "telegram_account_unknown",
                       "message": "The Telegram account this library came from isn't recorded. Start "
                                  "TeleSaved once with Telegram connected before exporting, or the new "
                                  "server will treat it as a different account (safe, but it forgets "
                                  "which Saved Messages and private-chat messages were already seen)."})
    if out_dir:
        out_abs = os.path.abspath(out_dir)
        if _within(out_abs, server.base_path) or _within(out_abs, server.download_dir):
            issues.append({"level": "blocking", "code": "bundle_inside_library",
                           "message": "Write the bundle outside the TeleSaved data and download folders."})
        free = _free_space(out_abs)
        if free is not None and free < total_bytes:
            issues.append({"level": "blocking", "code": "not_enough_space",
                           "message": f"The bundle needs {format_bytes(total_bytes)} but only "
                                      f"{format_bytes(free)} is free at {out_abs}."})
    return {
        "ok": not any(i["level"] == "blocking" for i in issues),
        "checked_at": now_stamp(),
        "app_version": server.app_version(),
        "base_path": server.base_path,
        "download_dir": server.download_dir,
        "telegram_account_id": account,
        "telegram_account_source": account_source,
        "counts": counts,
        "bytes": {"videos": video_bytes, "derived": derived_bytes, "total": total_bytes,
                  "total_human": format_bytes(total_bytes)},
        "issues": issues,
        "missing": missing,
        "unsafe": unsafe,
    }


# ── Copy with checksum ────────────────────────────────────────────────────────────────────────

def hash_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_hashed(src, dst):
    """Copy src to dst, hashing while copying. Returns (size, sha256).

    A dst that already has src's size is taken as done by an earlier, interrupted run
    (files are written to .part and renamed, so a partial file never has the final name);
    it is hashed so the caller still checks it.
    """
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.isfile(dst) and os.path.getsize(dst) == os.path.getsize(src):
        return os.path.getsize(dst), hash_file(dst)
    tmp = f"{dst}.part"
    h = hashlib.sha256()
    size = 0
    with open(src, "rb") as fi, open(tmp, "wb") as fo:
        for chunk in iter(lambda: fi.read(CHUNK), b""):
            h.update(chunk)
            fo.write(chunk)
            size += len(chunk)
    shutil.copystat(src, tmp)
    os.replace(tmp, dst)
    return size, h.hexdigest()


def _sqlite_snapshot(src, dst):
    """Consistent copy of a live or WAL-mode SQLite file."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = f"{dst}.tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    source = sqlite3.connect(src, timeout=30)
    target = sqlite3.connect(tmp)
    try:
        source.backup(target)
        target.execute("PRAGMA journal_mode=DELETE")
    finally:
        target.close()
        source.close()
    os.replace(tmp, dst)


# ── Export ────────────────────────────────────────────────────────────────────────────────────

_BUNDLE_FOLDER_HELP = (
    "On an NFS share root is usually mapped to an unprivileged user (root_squash), which may not "
    "own the folder. Name a folder that does not exist yet in a place that user can write, so the "
    "export creates it itself; or, on the file server, give the folder to that user and make it "
    "private (for example chown nobody:nogroup and chmod 700); or export to a local disk and copy "
    "the bundle across."
)


def _prepare_bundle_folder(bundle):
    """Create the bundle folder, make it private and mark it incomplete.

    The bundle holds the library database, account password hashes and, optionally, the
    Telegram login, so it must not be open to other users. Where this process may not change
    the folder's permissions (typically an NFS share with root_squash, where root acts as an
    unprivileged user that does not own the folder) a folder that is already private is
    accepted; one that others can open is refused rather than filled.
    """
    try:
        os.makedirs(bundle, exist_ok=True)
    except PermissionError as e:
        raise MigrationError(f"Cannot create {bundle}: {e.strerror}. {_BUNDLE_FOLDER_HELP}") from None
    try:
        os.chmod(bundle, 0o700)
    except PermissionError:
        mode = os.stat(bundle).st_mode & 0o777
        if mode & 0o077:
            raise MigrationError(
                f"Cannot make {bundle} private (mode {mode:03o}): this user may not change its "
                f"permissions, and other users can open it. {_BUNDLE_FOLDER_HELP}") from None
    try:
        with open(os.path.join(bundle, INCOMPLETE_MARKER), "w", encoding="utf-8") as f:
            f.write(now_stamp())
    except PermissionError as e:
        raise MigrationError(f"Cannot write to {bundle}: {e.strerror}. {_BUNDLE_FOLDER_HELP}") from None

def export_bundle(server, out_dir, *, skip_absolute=False, include_telegram_session=False, log=print):
    """Write a self-contained migration bundle to out_dir. Run with the service stopped.

    include_telegram_session also bundles the Telegram login and API credentials, so the
    receiving server can switch to this server's account (import --telegram incoming).
    """
    report = check_server(server, out_dir)
    if include_telegram_session and not os.path.isfile(server.session_file):
        raise MigrationError(f"No Telegram session at {server.session_file}. Sign in with "
                             "telesaved-telegram-login first, or export without --include-telegram-session.")
    blocking = [i for i in report["issues"] if i["level"] == "blocking"
                and not (skip_absolute and i["code"] == "absolute_paths")]
    if blocking:
        raise MigrationError("; ".join(i["message"] for i in blocking))
    bundle = os.path.abspath(out_dir)
    if os.path.exists(os.path.join(bundle, MANIFEST_NAME)) and not os.path.exists(os.path.join(bundle, INCOMPLETE_MARKER)):
        raise MigrationError(f"{bundle} already holds a finished bundle. Choose an empty folder.")
    _prepare_bundle_folder(bundle)
    data_dir = os.path.join(bundle, "data")
    media_dir = os.path.join(bundle, "media")
    skipped = set(report["unsafe"]) if skip_absolute else set()
    account = report["telegram_account_id"]

    log("Copying the database")
    bundle_db = os.path.join(data_dir, "telesaved.db")
    _sqlite_snapshot(server.db_file, bundle_db)
    with _connect(bundle_db) as conn:
        for key in skipped:
            for table, column in VIDEO_PATH_COLUMNS:
                if _table_exists(conn, table):
                    conn.execute(f"DELETE FROM {table} WHERE {column}=?", (key,))
        stamped = 0
        if account:
            rows = conn.execute("SELECT path, metadata_json FROM videos").fetchall()
            for row in rows:
                try:
                    meta = json.loads(row["metadata_json"] or "{}")
                except Exception:
                    continue
                if meta.get("message_id") not in (None, "") and not meta.get("telegram_account_id"):
                    meta["telegram_account_id"] = account
                    conn.execute("UPDATE videos SET metadata_json=? WHERE path=?", (json.dumps(meta), row["path"]))
                    stamped += 1
        # The new server records its own account and runs its own reconciliation.
        conn.execute("DELETE FROM app_meta WHERE key='telegram_account_id' OR key LIKE 'migration_%'")
        conn.commit()

    for name in DATA_FILES:
        src = os.path.join(server.base_path, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(data_dir, name))
    trash_index = _read_json(server.trash_index_file, {"items": []}) or {"items": []}
    _write_json(os.path.join(data_dir, "trash_index.json"), trash_index)
    auth = _read_json(server.auth_file, {}) or {}
    accounts = {
        "users": auth.get("users") or {},
        "groups": auth.get("groups") or {},
        "source_access": auth.get("source_access") or {"users": {}, "groups": {}},
    }
    _write_json(os.path.join(data_dir, "accounts.json"), accounts, private=True)
    telegram_session = False
    if include_telegram_session:
        session_copy = os.path.join(data_dir, "telegram", "session.session")
        _sqlite_snapshot(server.session_file, session_copy)
        os.chmod(session_copy, 0o600)
        cfg = _read_json(server.config_file, {}) or {}
        _write_json(os.path.join(data_dir, "telegram", "credentials.json"),
                    {"api_id": cfg.get("api_id"), "api_hash": cfg.get("api_hash"), "account_id": account},
                    private=True)
        telegram_session = True

    files = []
    videos = {}
    changed = []
    with _connect(bundle_db) as conn:
        rows = conn.execute("SELECT path, metadata_json FROM videos ORDER BY path").fetchall()
    total = len(rows)
    for idx, row in enumerate(rows, start=1):
        key = row["path"]
        src = server.find_video(key) if key not in skipped else None
        if not src:
            continue
        rel = "library/" + key.replace("\\", "/")
        size, sha = copy_hashed(src, os.path.join(media_dir, *rel.split("/")))
        try:
            indexed = str(json.loads(row["metadata_json"] or "{}").get("sha256") or "")
        except Exception:
            indexed = ""
        if indexed and indexed != sha:
            changed.append(key)
        videos[key] = {"file": rel, "size": size, "sha256": sha}
        files.append({"path": rel, "size": size, "sha256": sha})
        if idx % 50 == 0 or idx == total:
            log(f"Videos: {idx}/{total}")
    derived = 0
    for rel, abs_path in _derived_files(server):
        size, sha = copy_hashed(abs_path, os.path.join(media_dir, *rel.split("/")))
        files.append({"path": rel, "size": size, "sha256": sha})
        derived += 1
    log(f"Derived files: {derived}")

    manifest = {
        "format": BUNDLE_FORMAT,
        "format_version": BUNDLE_VERSION,
        "created_at": now_stamp(),
        "app_version": report["app_version"],
        "schema_version": int(report["counts"].get("schema_version") or SQLITE_SCHEMA_VERSION),
        "source": {
            "base_path": server.base_path,
            "download_dir": server.download_dir,
            "telegram_account_id": account,
            "telegram_account_source": report["telegram_account_source"],
            "telegram_session_included": telegram_session,
        },
        "counts": {**report["counts"], "telegram_items_stamped": stamped},
        "bytes": sum(f["size"] for f in files),
        "videos": videos,
        "files": files,
        "missing": report["missing"],
        "skipped_unsafe": sorted(skipped),
        "changed_since_indexed": changed,
        "users": sorted(accounts["users"].keys()),
    }
    _write_json(os.path.join(bundle, MANIFEST_NAME), manifest)
    os.remove(os.path.join(bundle, INCOMPLETE_MARKER))
    return {
        "ok": True,
        "bundle": bundle,
        "videos": len(videos),
        "files": len(files),
        "bytes": manifest["bytes"],
        "bytes_human": format_bytes(manifest["bytes"]),
        "missing": len(report["missing"]),
        "skipped_unsafe": len(skipped),
        "changed_since_indexed": changed[:SAMPLE],
        "telegram_account_id": account,
        "telegram_session_included": telegram_session,
        "users": manifest["users"],
    }


# ── Verify ────────────────────────────────────────────────────────────────────────────────────

def _safe_bundle_rel(rel):
    rel = str(rel or "")
    parts = rel.split("/")
    if not rel or rel.startswith("/") or "\\" in rel or ".." in parts or "" in parts:
        return False
    return parts[0] == "library" or parts[0] in DERIVED_DIRS


def load_manifest(bundle):
    bundle = os.path.abspath(bundle)
    if os.path.exists(os.path.join(bundle, INCOMPLETE_MARKER)):
        raise MigrationError(f"{bundle} is an unfinished export. Run the export again to finish it.")
    manifest = _read_json(os.path.join(bundle, MANIFEST_NAME), None)
    if not isinstance(manifest, dict) or manifest.get("format") != BUNDLE_FORMAT:
        raise MigrationError(f"{bundle} is not a TeleSaved migration bundle.")
    if int(manifest.get("format_version") or 0) > BUNDLE_VERSION:
        raise MigrationError("This bundle was made by a newer TeleSaved. Upgrade this server first.")
    for entry in manifest.get("files") or []:
        if not _safe_bundle_rel(entry.get("path")):
            raise MigrationError(f"Unsafe path in bundle manifest: {entry.get('path')!r}")
    for key in (manifest.get("videos") or {}):
        if _unsafe_key(key):
            raise MigrationError(f"Unsafe library path in bundle manifest: {key!r}")
    return manifest


def verify_bundle(bundle, full=True):
    """Check that every file the manifest lists is present, the right size and (full) unchanged."""
    manifest = load_manifest(bundle)
    bundle = os.path.abspath(bundle)
    problems = []
    if not os.path.isfile(os.path.join(bundle, "data", "telesaved.db")):
        problems.append({"path": "data/telesaved.db", "problem": "missing"})
    for entry in manifest.get("files") or []:
        path = os.path.join(bundle, "media", *entry["path"].split("/"))
        if not os.path.isfile(path):
            problems.append({"path": entry["path"], "problem": "missing"})
        elif os.path.getsize(path) != int(entry.get("size") or 0):
            problems.append({"path": entry["path"], "problem": "size differs"})
        elif full and hash_file(path) != entry.get("sha256"):
            problems.append({"path": entry["path"], "problem": "checksum differs"})
    return {"ok": not problems, "checked": len(manifest.get("files") or []), "full": bool(full),
            "problem_count": len(problems), "problems": problems[:200]}


# ── Import ────────────────────────────────────────────────────────────────────────────────────

def parse_user_map(pairs):
    out = {}
    for pair in pairs or []:
        if "=" not in str(pair):
            raise MigrationError(f"--map-user needs OLD=NEW, got {pair!r}")
        old, new = str(pair).split("=", 1)
        old_n, new_n = normalize_username(old), normalize_username(new)
        if not old_n or not new_n:
            raise MigrationError(f"--map-user needs two valid usernames, got {pair!r}")
        out[old_n] = new_n
    return out


def _union(first, second):
    out = list(first or [])
    for item in second or []:
        if item not in out:
            out.append(item)
    return out


def merge_accounts(target_auth, bundle_accounts, user_map, create_users=True):
    """Merge the bundle's users, groups and source access into the target's auth data."""
    users = target_auth.setdefault("users", {})
    groups = target_auth.setdefault("groups", {})
    access = target_auth.setdefault("source_access", {})
    access_users = access.setdefault("users", {})
    access_groups = access.setdefault("groups", {})
    result = {"merged": [], "created": [], "skipped": [], "groups_added": []}
    for name, group in (bundle_accounts.get("groups") or {}).items():
        if name not in groups:
            groups[name] = group
            result["groups_added"].append(name)
    for name, grants in ((bundle_accounts.get("source_access") or {}).get("groups") or {}).items():
        access_groups[name] = _union(access_groups.get(name), grants)
    bundle_grants = (bundle_accounts.get("source_access") or {}).get("users") or {}
    for old, record in sorted((bundle_accounts.get("users") or {}).items()):
        new = user_map.get(old, old)
        grants = bundle_grants.get(old) or []
        if new in users:
            access_users[new] = _union(access_users.get(new), grants)
            result["merged"].append({"from": old, "to": new})
        elif create_users:
            user = dict(record or {})
            user["username"] = new
            if new != old:
                user["migrated_from"] = old
            user["groups"] = [g for g in (user.get("groups") or []) if g in groups] or ["Users"]
            user["updated_at"] = now_stamp()
            users[new] = user
            access_users[new] = _union(access_users.get(new), grants)
            result["created"].append({"from": old, "to": new, "auth_backend": user.get("auth_backend", "local")})
        else:
            result["skipped"].append(old)
    return result


def _resolve_owner(name):
    if not name or os.name != "posix":
        return None
    import pwd  # posix only
    try:
        pw = pwd.getpwnam(name)
    except KeyError as e:
        raise MigrationError(f"No system user named {name!r} to own the imported files.") from e
    return pw.pw_uid, pw.pw_gid


def default_owner():
    """The service user when running as root on the server, else None (leave ownership alone)."""
    if os.name != "posix" or os.geteuid() != 0:
        return None
    try:
        import pwd
        pwd.getpwnam(SERVICE_USER)
        return SERVICE_USER
    except KeyError:
        return None


def _chown(path, owner_ids, stop_at=None):
    """chown path and its parent folders up to (not including) stop_at."""
    if not owner_ids:
        return
    uid, gid = owner_ids
    current = os.path.abspath(path)
    stop = os.path.abspath(stop_at) if stop_at else None
    while True:
        try:
            os.chown(current, uid, gid)
        except OSError:
            pass
        parent = os.path.dirname(current)
        if not stop or parent == current or not _within(parent, stop) or parent == stop:
            break
        current = parent


def _target_video_count(server):
    if not os.path.isfile(server.db_file):
        return 0
    with _connect(server.db_file) as conn:
        return _count(conn, "videos")


def _safety_backup(server, stamp):
    """Back up the target's data the way the Backups page does, so it can be restored there."""
    os.makedirs(server.backup_dir, exist_ok=True)
    path = os.path.join(server.backup_dir, f"telesaved-backup-{stamp}-pre-migration.zip")
    snapshot = None
    if os.path.isfile(server.db_file):
        snapshot = os.path.join(server.backup_dir, f".pre-migration-{stamp}.db")
        _sqlite_snapshot(server.db_file, snapshot)
    try:
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps({
                "app": "TeleSaved AI", "created_at": now_stamp(), "type": "metadata_backup",
                "includes_media": False, "reason": "before migration import"}, indent=2))
            if snapshot:
                zf.write(snapshot, "telesaved.db")
            for src, arcname in ((server.state_file, "state.json"), (server.settings_file, "settings.json"),
                                 (os.path.join(server.base_path, "feedback.json"), "feedback.json"),
                                 (server.trash_index_file, "trash_index.json")):
                if os.path.isfile(src):
                    zf.write(src, arcname)
    finally:
        if snapshot and os.path.exists(snapshot):
            os.remove(snapshot)
    auth_copy = None
    if os.path.isfile(server.auth_file):
        auth_copy = os.path.join(server.backup_dir, f"auth-pre-migration-{stamp}.json")
        shutil.copy2(server.auth_file, auth_copy)
        os.chmod(auth_copy, 0o600)
    return {"backup": path, "auth_copy": auth_copy}


TELEGRAM_CHOICES = ("keep", "incoming")


def _bundle_has_session(bundle):
    return os.path.isfile(os.path.join(bundle, "data", "telegram", "session.session"))


def _check_import(server, bundle, manifest, user_map, telegram):
    schema = int(manifest.get("schema_version") or 0)
    if schema > SQLITE_SCHEMA_VERSION:
        raise MigrationError(f"The bundle's database is schema {schema}; this TeleSaved understands up to "
                             f"{SQLITE_SCHEMA_VERSION}. Upgrade TeleSaved here first.")
    if telegram not in TELEGRAM_CHOICES:
        raise MigrationError(f"--telegram must be one of: {', '.join(TELEGRAM_CHOICES)}")
    if telegram == "incoming" and not _bundle_has_session(bundle):
        raise MigrationError("--telegram incoming needs a bundle exported with --include-telegram-session.")
    accounts = _read_json(os.path.join(bundle, "data", "accounts.json"), {}) or {}
    unknown = sorted(set(user_map) - set((accounts.get("users") or {}).keys()))
    if unknown:
        raise MigrationError(f"--map-user names users that aren't in the bundle: {', '.join(unknown)}")
    return accounts


def _target_for(server, rel):
    """(absolute destination, root it must stay under) for a bundle media path."""
    parts = rel.split("/")
    if parts[0] == "library":
        dst, root = os.path.join(server.download_dir, *parts[1:]), server.download_dir
    else:
        dst, root = os.path.join(server.base_path, *parts), server.base_path
    if not _within(dst, root):
        raise MigrationError(f"Bundle path escapes the target folder: {rel!r}")
    return dst, root


def _place_files(placements, *, move, owner_ids, log):
    """Copy (or move) bundle files into place, checking each against its manifest checksum.

    placements: [(src, dst, root, entry)]. A dst that already exists must hold the same bytes.
    Callers check sizes and space first, so a failure here is a corrupt bundle file.
    """
    placed = 0
    for idx, (src, dst, root, entry) in enumerate(placements, start=1):
        expected = entry.get("sha256")
        if os.path.isfile(dst):
            if hash_file(dst) != expected:
                raise MigrationError(f"{entry['path']} already exists here with different content.")
        elif move:
            if hash_file(src) != expected:
                raise MigrationError(f"{entry['path']} in the bundle doesn't match its checksum.")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.move(src, dst)
            placed += 1
        else:
            _size, sha = copy_hashed(src, dst)
            if sha != expected:
                os.remove(dst)
                raise MigrationError(f"{entry['path']} in the bundle doesn't match its checksum.")
            placed += 1
        _chown(dst, owner_ids, stop_at=root)
        if idx % 200 == 0 or idx == len(placements):
            log(f"Files: {idx}/{len(placements)}")
    return placed


def _check_space(server, placements, move):
    needed = sum(int(entry.get("size") or 0) for _src, dst, _root, entry in placements if not os.path.exists(dst))
    if not move:
        free = _free_space(server.download_dir)
        if free is not None and free < needed:
            raise MigrationError(f"The files need {format_bytes(needed)} but only {format_bytes(free)} is free.")


def _install_telegram_session(server, bundle, stamp, owner_ids):
    """Switch this server to the bundle's Telegram login and API credentials (old ones backed up)."""
    os.makedirs(server.backup_dir, exist_ok=True)
    backups = {}
    if os.path.isfile(server.session_file):
        backups["session"] = os.path.join(server.backup_dir, f"telegram-session-pre-migration-{stamp}.session")
        shutil.copy2(server.session_file, backups["session"])
        os.chmod(backups["session"], 0o600)
    for suffix in ("-journal", "-wal", "-shm"):
        if os.path.exists(server.session_file + suffix):
            os.remove(server.session_file + suffix)
    shutil.copy2(os.path.join(bundle, "data", "telegram", "session.session"), server.session_file)
    os.chmod(server.session_file, 0o600)
    creds = _read_json(os.path.join(bundle, "data", "telegram", "credentials.json"), {}) or {}
    cfg = _read_json(server.config_file, {}) or {}
    if os.path.isfile(server.config_file):
        backups["config"] = os.path.join(server.backup_dir, f"config-pre-migration-{stamp}.json")
        shutil.copy2(server.config_file, backups["config"])
        os.chmod(backups["config"], 0o600)
    if creds.get("api_id") and creds.get("api_hash"):
        cfg["api_id"] = creds["api_id"]
        cfg["api_hash"] = creds["api_hash"]
        cfg.setdefault("base_path", server.base_path)
        _write_json(server.config_file, cfg, private=True)
    for path in (server.session_file, server.config_file):
        if os.path.exists(path):
            _chown(path, owner_ids, stop_at=server.app_dir)
    return backups


def import_bundle(server, bundle, *, user_map=None, create_users=True, move=False, replace=False,
                  merge=False, telegram="keep", owner=None, log=print):
    """Place a bundle's files and data on this server. Run with the service stopped.

    An empty library receives the bundle as it is. A library that already has videos needs
    merge=True (combine both, see telesaved.migration_merge) or replace=True (backed up first).
    telegram chooses whose Telegram login the server keeps: "keep" this server's, or "incoming"
    (the bundle's, when it was exported with include_telegram_session).

    Files are placed and checked before any data changes, so a bad copy stops the import
    with the target's database, settings and accounts untouched.
    """
    manifest = load_manifest(bundle)
    bundle = os.path.abspath(bundle)
    user_map = dict(user_map or {})
    accounts = _check_import(server, bundle, manifest, user_map, telegram)
    owner_ids = _resolve_owner(owner)
    existing = _target_video_count(server)
    if existing and merge:
        from telesaved import migration_merge
        return migration_merge.merge_bundle(server, bundle, manifest, accounts, user_map=user_map,
                                            create_users=create_users, move=move, telegram=telegram,
                                            owner_ids=owner_ids, log=log)
    if existing and not replace:
        raise MigrationError(f"This server's library already has {existing} videos. Pass --merge to combine "
                             "the two libraries, or --replace to replace this one (a backup is taken first).")
    download_dir = server.download_dir

    placements = []
    for entry in manifest.get("files") or []:
        dst, root = _target_for(server, entry["path"])
        src = os.path.join(bundle, "media", *entry["path"].split("/"))
        if not os.path.isfile(src):
            raise MigrationError(f"The bundle is missing {entry['path']}. Run verify, then copy the bundle again.")
        placements.append((src, dst, root, entry))
    conflicts = [entry["path"] for _src, dst, _root, entry in placements
                 if os.path.exists(dst) and (not os.path.isfile(dst) or os.path.getsize(dst) != int(entry.get("size") or 0))]
    if conflicts:
        raise MigrationError(f"{len(conflicts)} files already exist on this server with different content, "
                             f"for example {conflicts[0]}. Nothing was changed.")
    _check_space(server, placements, move)

    log(f"Placing {len(placements)} files")
    placed = _place_files(placements, move=move, owner_ids=owner_ids, log=log)

    stamp = _stamp_for_filename()
    safety = _safety_backup(server, stamp)
    log(f"Backed up this server's data to {safety['backup']}")

    # Database: replace the file and drop any WAL/SHM that belonged to the old one.
    for suffix in ("-wal", "-shm"):
        if os.path.exists(server.db_file + suffix):
            os.remove(server.db_file + suffix)
    tmp_db = f"{server.db_file}.migrate-tmp"
    shutil.copy2(os.path.join(bundle, "data", "telesaved.db"), tmp_db)
    os.replace(tmp_db, server.db_file)
    source = manifest.get("source") or {}
    incoming_account = str(source.get("telegram_account_id") or "")
    renamed = {old: new for old, new in user_map.items() if old != new}
    with _connect(server.db_file) as conn:
        conn.execute("DELETE FROM app_meta WHERE key='telegram_account_id'")
        meta_rows = [("migration_imported_at", now_stamp()),
                     ("migration_source_version", str(manifest.get("app_version") or "")),
                     ("migration_source_telegram_account", incoming_account)]
        if telegram == "incoming":
            # The library's own login comes along, so nothing needs reconciling on connect.
            meta_rows += [("migration_telegram_reconciled", "1")]
            if incoming_account:
                meta_rows.append(("telegram_account_id", incoming_account))
        else:
            meta_rows.append(("migration_telegram_reconciled", "0"))
        for key, value in meta_rows:
            conn.execute("INSERT OR REPLACE INTO app_meta(key, value) VALUES (?, ?)", (key, value))
        if _table_exists(conn, "tag_suggestions"):
            for old, new in renamed.items():
                conn.execute("UPDATE tag_suggestions SET suggested_by=? WHERE suggested_by=?", (new, old))
        if _table_exists(conn, "audit_log"):
            detail = (f"Imported {len(manifest.get('videos') or {})} videos from TeleSaved "
                      f"{manifest.get('app_version') or '?'}; Telegram: {telegram}; user map: "
                      + (", ".join(f"{o}->{n}" for o, n in sorted(renamed.items())) or "none"))
            conn.execute("INSERT INTO audit_log (actor, action, detail, created_at) VALUES (?, ?, ?, ?)",
                         ("system", "migration.import", detail[:240], now_stamp()))

    # Settings: the library's settings, with this server's download directory.
    settings = _read_json(os.path.join(bundle, "data", "settings.json"), {}) or {}
    target_download = server.settings().get("download_directory")
    if target_download:
        settings["download_directory"] = target_download
    else:
        settings.pop("download_directory", None)
    _write_json(server.settings_file, settings)
    for name in ("feedback.json", "tag_mappings.json"):
        src = os.path.join(bundle, "data", name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(server.base_path, name))
    trash = _read_json(os.path.join(bundle, "data", "trash_index.json"), {"items": []}) or {"items": []}
    for item in trash.get("items") or []:
        if isinstance(item, dict) and item.get("original_root"):
            item["original_root"] = download_dir
    _write_json(server.trash_index_file, trash)
    _drop_caches(server)

    target_auth = _load_target_auth(server)
    account_result = merge_accounts(target_auth, accounts, user_map, create_users=create_users)
    _write_json(server.auth_file, target_auth, private=True)
    telegram_backups = _install_telegram_session(server, bundle, stamp, owner_ids) if telegram == "incoming" else {}
    _chown_data_files(server, owner_ids)

    result = {
        "ok": True,
        "mode": "replace" if existing else "new",
        "imported_at": now_stamp(),
        "bundle": bundle,
        "source_version": manifest.get("app_version"),
        "videos": len(manifest.get("videos") or {}),
        "files": len(placements),
        "files_placed": placed,
        "download_dir": download_dir,
        "telegram": telegram,
        "telegram_source_account": incoming_account,
        "telegram_backups": telegram_backups,
        "accounts": account_result,
        "user_map": user_map,
        "safety_backup": safety,
        "missing_at_source": len(manifest.get("missing") or []),
    }
    _write_json(os.path.join(server.base_path, f"migration-import-{stamp}.json"), result)
    return result


def _drop_caches(server):
    """Caches rebuilt from the database on start; the legacy snapshot is rewritten on the first save."""
    for name in ("faiss_index.bin", "faiss_keys.json", "state.json"):
        path = os.path.join(server.base_path, name)
        if os.path.exists(path):
            os.remove(path)


def _load_target_auth(server):
    target_auth = _read_json(server.auth_file, None)
    if not isinstance(target_auth, dict):
        target_auth = {"version": 1, "enabled": True, "created_at": now_stamp(), "users": {}, "groups": {},
                       "source_access": {"users": {}, "groups": {}}, "settings": {}}
    return target_auth


def _chown_data_files(server, owner_ids):
    for path in (server.db_file, server.settings_file, server.trash_index_file, server.auth_file,
                 os.path.join(server.base_path, "feedback.json"), os.path.join(server.base_path, "tag_mappings.json")):
        if os.path.exists(path):
            _chown(path, owner_ids, stop_at=server.base_path)


# ── Command line ──────────────────────────────────────────────────────────────────────────────

def _print_issues(report):
    for issue in report.get("issues") or []:
        print(f"  [{issue['level']}] {issue['message']}")
        for path in issue.get("paths") or []:
            print(f"      {path}")


def build_parser():
    """The telesaved-migrate command line; man/telesaved-migrate.8 documents every option here."""
    parser = argparse.ArgumentParser(prog="telesaved-migrate",
                                     description="Move a TeleSaved library, with its files and data, to a new server "
                                                 "or merge it into a running one.")
    parser.add_argument("--app-dir", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    parser.add_argument("--base-path", default=None, help="TeleSaved data folder (default: from config.json)")
    parser.add_argument("--json", action="store_true", help="Print the result as JSON")
    sub = parser.add_subparsers(dest="command", required=True)
    p_check = sub.add_parser("check", help="Report what would move and anything that blocks it")
    p_check.add_argument("--out", default=None, help="Bundle folder, to check free space there")
    p_export = sub.add_parser("export", help="Write a migration bundle (service stopped)")
    p_export.add_argument("out")
    p_export.add_argument("--skip-absolute", action="store_true",
                          help="Leave out videos indexed by an absolute path (listed in the manifest)")
    p_export.add_argument("--include-telegram-session", action="store_true",
                          help="Also bundle this server's Telegram login, so the receiving server can use it "
                               "(import --telegram incoming). Gives full access to the account: keep the bundle private.")
    p_verify = sub.add_parser("verify", help="Check a bundle after copying it")
    p_verify.add_argument("bundle")
    p_verify.add_argument("--quick", action="store_true", help="Check presence and sizes only, not checksums")
    p_import = sub.add_parser("import", help="Import a bundle into this server (service stopped)")
    p_import.add_argument("bundle")
    p_import.add_argument("--map-user", action="append", default=[], metavar="OLD=NEW",
                          help="Give OLD's source access to NEW on this server (repeatable)")
    p_import.add_argument("--skip-users", action="store_true",
                          help="Don't create users that don't exist on this server")
    p_import.add_argument("--move", action="store_true",
                          help="Move files out of the bundle instead of copying (saves space)")
    p_import.add_argument("--replace", action="store_true",
                          help="Replace a library that already has videos (backed up first)")
    p_import.add_argument("--merge", action="store_true",
                          help="Combine the bundle with a library that already has videos")
    p_import.add_argument("--telegram", choices=TELEGRAM_CHOICES, default="keep",
                          help="Which Telegram login this server keeps: its own (keep, default) or the "
                               "bundle's (incoming; needs export --include-telegram-session)")
    p_import.add_argument("--owner", default=None,
                          help=f"System user to own imported files (default: {SERVICE_USER} when run as root)")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    server = Server(args.app_dir, args.base_path)
    quiet = (lambda *_a, **_k: None) if args.json else print
    try:
        if args.command == "check":
            result = check_server(server, args.out)
            if not args.json:
                c = result["counts"]
                print(f"TeleSaved {result['app_version']} at {result['base_path']}")
                print(f"Videos: {c['videos']} ({c['video_files']} files, {result['bytes']['total_human']} with derived files)")
                print(f"Transcripts: {c['transcripts']}  People's tag decisions: {c['person_labels']}  "
                      f"Raw scores: {c['raw_scores']}  Learned models: {c['learned_models']}")
                print(f"Trash items: {c['trash_items']}  Users: {c['users']}")
                print(f"Telegram account: {result['telegram_account_id'] or 'unknown'} ({result['telegram_account_source']})")
                _print_issues(result)
                print("Ready to export." if result["ok"] else "Not ready: fix the blocking items above.")
        elif args.command == "export":
            result = export_bundle(server, args.out, skip_absolute=args.skip_absolute,
                                   include_telegram_session=args.include_telegram_session, log=quiet)
            if not args.json:
                print(f"Bundle written to {result['bundle']}: {result['videos']} videos, {result['files']} files, "
                      f"{result['bytes_human']}.")
                if result["telegram_session_included"]:
                    print("It includes this server's Telegram login. Anyone with the bundle can use that account: "
                          "keep it private and delete it after the import.")
                print("Copy the whole folder to the new server, then run: telesaved-migrate verify <folder>")
        elif args.command == "verify":
            result = verify_bundle(args.bundle, full=not args.quick)
            if not args.json:
                print(f"Checked {result['checked']} files: " + ("all good." if result["ok"] else
                      f"{result['problem_count']} problems."))
                for problem in result["problems"][:SAMPLE]:
                    print(f"  {problem['path']}: {problem['problem']}")
        else:
            result = import_bundle(server, args.bundle, user_map=parse_user_map(args.map_user),
                                   create_users=not args.skip_users, move=args.move, replace=args.replace,
                                   merge=args.merge, telegram=args.telegram,
                                   owner=args.owner or default_owner(), log=quiet)
            if not args.json:
                acc = result["accounts"]
                if result["mode"] == "merge":
                    print(f"Merged {result['videos']} videos into {result['download_dir']}: {result['videos_new']} new, "
                          f"{result['videos_renamed']} renamed (same path, different video), "
                          f"{result['videos_already_here']} already here.")
                    for item in result["renamed_sample"]:
                        print(f"  renamed {item['from']} -> {item['to']}")
                    kept = result["settings"]["kept_this_server"]
                    if kept:
                        print(f"Settings that differ kept this server's value: {', '.join(kept[:10])}"
                              + (" ..." if len(kept) > 10 else ""))
                    print("Retrain learning (AI Tag Studio -> Learning) to learn from both libraries.")
                else:
                    print(f"Imported {result['videos']} videos ({result['files']} files) into {result['download_dir']}.")
                if result["telegram"] == "incoming":
                    print("Telegram now uses the incoming server's login; this server's previous login is backed up "
                          "in the backups folder.")
                print(f"Users merged: {len(acc['merged'])}  created: {len(acc['created'])}  skipped: {len(acc['skipped'])}")
                for item in acc["created"]:
                    print(f"  created {item['to']}" + (f" (was {item['from']})" if item["to"] != item["from"] else ""))
                for name in acc["skipped"]:
                    print(f"  skipped {name}: no account here; use --map-user {name}=<name> to keep their access")
                print(f"This server's previous data is backed up at {result['safety_backup']['backup']}.")
                print("TeleSaved starts again now. If Telegram isn't signed in here, run telesaved-telegram-login.")
    except MigrationError as e:
        if args.json:
            print(json.dumps({"ok": False, "error": str(e)}))
        else:
            print(f"Stopped: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
