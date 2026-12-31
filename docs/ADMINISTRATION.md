# Administration Guide

The Administration section contains operational views and controls accessible from the sidebar under Administration.

## Dashboard

Shows library statistics, source distribution, storage usage, and job status counts.

## Sources

Manage Telegram sources. Each source can be a channel, group, saved messages, or chat. Per-source settings include auto-download, pipeline controls, lookback window, and metadata preservation.

## Jobs

Tracks all background operations: downloads, index sweeps, audio analysis, duplicate scans, cleanup actions, backups, and reprocessing. Each job shows status and supports pause, resume, and cancel.

### Limp mode

When TeleSaved detects that Telegram is unreachable, it enters limp mode automatically:

- All active download and sync jobs are paused with reason `connectivity_lost`.
- A banner appears in the UI: "No internet connection — Telegram sync paused. Your library is still available."
- Connectivity is polled on a backoff schedule.
- When connectivity is restored, `connectivity_lost`-paused jobs resume automatically. Jobs manually paused by the user are not affected.

## Review Studio

Single-item sequential review workflow. Each video is presented one at a time with thumbnail, metadata, and AI tags. Actions:

- **Accept** — marks the item as reviewed.
- **Skip** — defers it without accepting.
- **+ Suggest Tag** — submits a new tag suggestion to the Admin approval queue (available to users with `tags.manage` permission).

## AI Tag Studio (Tag Management)

### Tags

One row per tag: videos carrying it (decided by the AI vs. set by a person), a confidence histogram with the threshold marked, threshold, weight, the nudge from recent edits, and training labels from people. Click a tag to tune it and see its videos.

- **Threshold.** Drag the slider over the histogram to see how many videos would gain and lose the tag. **Apply to library** re-tags every video from its stored score in seconds, without re-reading frames. Videos whose tags a person set never change.
- **Weight.** Multiplies the AI's raw score. Videos processed since 4.6.0 keep their raw scores, so a new weight re-scores and re-tags them instantly, with a gain/lose preview first. Videos processed earlier change only with a full rescore, and the studio counts them and estimates how long it would take. Videos whose tags a person set never change.
- **Learning.** What the tag's learned model learned from: one-by-one and bulk decisions, agreement on held-out decisions with prompts alone and with learning, and the share of the score learning gets.
- **Prompts.** The phrases CLIP compares each frame against. Edit them, or give a custom tag prompts so the AI can score it (lower its threshold from the 0.99 default once it has scores). **Estimate effect** gives an approximate gain/lose count from stored embeddings. Saved prompts apply to newly processed videos without a restart, and every tag can be restored to its default prompts. Prompt edits are audit-logged.
- Clip and Movie come from video length, so they have nothing to tune.

### Learning

**Retrain now** trains a small model per AI-scored tag on people's decisions: tags they added, kept or removed, one by one or in bulk. The AI's own decisions are never used. Retraining reads only stored data (embeddings, labels, raw scores) and takes seconds.

- A tag needs at least 20 "has it" and 20 "doesn't" decisions on videos with a stored embedding.
- One decision in five is held out to check the model. The model gets a share of the score (at most 80 %) only when it beats the prompts on those held-out decisions. The share grows with the improvement.
- The learned share applies to newly downloaded videos. A retrain or a full rescore never changes an existing video's tags. Learning reaches existing videos only through proposals that a person approves in Review Studio; see below.
- **Bulk decisions count as** sets the weight of a batch decision against a one-by-one decision, 0.5–0.67 (default 0.6). It takes effect at the next retrain.

Retraining and bulk-weight changes are audit-logged.

### Model proposals in Review Studio

Each retrain compares, for every video, what the tags would be with learning to what they are now. Where learning alone would add or remove a tag, it proposes the change. Proposals appear in Review Studio under **Model proposal**, grouped per tag and direction, such as "Beach: add" or "Beach: remove". Each group lists the videos closest to the threshold first.

A video never gets a proposal when:
- a person set its tags (a manual override);
- a person already said yes or no to that tag on it;
- the difference comes from something other than learning, such as a threshold you haven't applied yet;
- it has no stored embedding or prompt score.

You only see proposals for sources you can access.

- **Approve** applies the change the same way a manual tag edit does, so the video's tags become person-decided and it gets no further proposals.
- **Reject** leaves the tags as they are.
- Every decision is training evidence for the next retrain:
  - an approved add or a rejected removal counts as "has it";
  - an approved removal or a rejected add counts as "doesn't".
- One proposal at a time counts fully. Approving or rejecting several at once counts at the bulk weight.
- Untick any video in a group before approving or rejecting the rest.
- The next retrain replaces every pending proposal. A proposal whose video changed in the meantime is marked stale and changes nothing.

Approvals and rejections are audit-logged.

### Scoring

The full rescore (with a time estimate measured from your last rescore; it also stores raw scores, and uses prompt scores only) and the NudeNet confidence threshold (default 0.5, range 0.1–0.95; detections below it are stored as `null`). This replaces the separate Scoring screen.

### Suggestions

Lists tag suggestions submitted by users with `tags.manage` permission. For each suggestion:

- **Add as new tag** — adds the tag to the vocabulary and records the originating video as `label_source: user_confirmed`.
- **Merge into** — maps the suggestion to an existing tag, picked from a list; originating video tagged with that tag.
- **Reject** — removes the suggestion; vocabulary unchanged.

### Display Mappings

Table editor for `tag_mappings.json`. Maps `ai_signals` field values to human-readable display tags. Changes take effect after saving and reloading the library. File is also editable directly at `{base_path}/tag_mappings.json`.

### Prepare for learning

Labels legacy tag assignments that predate v4.5.0 as AI-decided, so corrections to them count as training evidence. Shown only while there are any.

## Duplicates

- Exact duplicates are SHA256 byte-for-byte matches.
- Possible duplicates use size/duration and optional visual similarity signals.
- Delete All Exact Duplicates keeps one copy per exact duplicate group and moves extras to Trash. You can keep using TeleSaved meanwhile: files that change during the scan are skipped.

## Audio Intelligence

Whisper runs through the configured CLI path and writes diagnostics to `whisper.log`. Analysis is triggered per-video from the detail page Audio tab. Results include:

- Timestamped transcript viewable in the Audio tab.
- Detected language stored as `audio_language` (ISO 639-1), filterable in advanced search.
- SRT and VTT subtitle export buttons on the Audio tab.

## Users & Access

Create local users and groups, assign permissions, grant source access, configure LDAP, and test identity backend settings. See [User Management](USER_MANAGEMENT.md) and [Access Control](ACCESS_CONTROL.md).

## System

Runtime settings editor. Displays and edits all configurable values without editing `config.json` directly.

### Network addresses

Shows the server addresses on which TeleSaved answers. By default that is all of them. Limit them before you invite friends: set [`bind_host`](CONFIGURATION.md#bind_host) in `config.json` on the server and restart TeleSaved. The page also shows addresses that aren't available or aren't written correctly.

### Privacy PIN

Locks TeleSaved on a shared device until someone enters the PIN. There is one PIN for all users, and each still signs in with their own account first.

- **Turn it on:** tick **Lock TeleSaved with a PIN**, enter a PIN of at least 4 characters twice, and save. Everyone else has to enter it from then on, also after you change it.
- **When it locks:** after the set number of minutes without activity (15 by default), at sign-out, or with **Lock** in the sidebar. A playing video counts as activity.
- **Wrong PINs:** see [SECURITY.md](../SECURITY.md#privacy-pin) for the limits.
- **Forgotten PIN:** see [Troubleshooting](TROUBLESHOOTING.md#forgotten-privacy-pin).

## Logs

System log viewer (live tail) and feedback viewer. Logs are also available at `{base_path}/telesaved.log`.

## Backups

Metadata backups include state/config-related data, not the original media files. Maintain independent media backups.

Restoring a backup on this page keeps the audit log: it then holds the entries from before and after the backup. The manual procedure below replaces the whole database, including the log.

### What is backed up

- `telesaved.db` — all video metadata, tags, transcripts, ratings, watch-later, personal states.
- `config.json` — Telegram credentials and vault path.
- `settings.json` — runtime configuration overrides.
- `auth.json` — local user accounts and groups.
- `tag_mappings.json` — AI signal → display tag mappings.

Media files (the videos themselves) are **not** backed up — they live at `{base_path}` and must be backed up independently.

### Manual backup procedure

```bash
# Stop the service, so that the files belong together
sudo systemctl stop telesaved

# Copy the critical metadata files
VAULT=/path/to/your/base_path
BACKUP=/path/to/backup/destination/$(date +%Y%m%d-%H%M%S)
mkdir -p "$BACKUP"
cp "$VAULT/telesaved.db"       "$BACKUP/"
cp "$VAULT/telesaved.db-wal"   "$BACKUP/" 2>/dev/null || true   # the newest changes, if there are any
cp /opt/telesaved/config.json  "$BACKUP/"
cp "$VAULT/settings.json"      "$BACKUP/" 2>/dev/null || true
cp "$VAULT/auth.json"          "$BACKUP/" 2>/dev/null || true
cp "$VAULT/tag_mappings.json"  "$BACKUP/" 2>/dev/null || true

sudo systemctl start telesaved
```

### Restore procedure

```bash
sudo systemctl stop telesaved

VAULT=/path/to/your/base_path
BACKUP=/path/to/backup/destination/20240101-120000  # your backup folder

rm -f "$VAULT/telesaved.db-wal" "$VAULT/telesaved.db-shm"   # these belong to the database you replace
cp "$BACKUP/telesaved.db"      "$VAULT/"
cp "$BACKUP/telesaved.db-wal"  "$VAULT/" 2>/dev/null || true
cp "$BACKUP/config.json"       /opt/telesaved/
cp "$BACKUP/settings.json"     "$VAULT/" 2>/dev/null || true
cp "$BACKUP/auth.json"         "$VAULT/" 2>/dev/null || true
cp "$BACKUP/tag_mappings.json" "$VAULT/" 2>/dev/null || true

sudo systemctl start telesaved
```

### Corrupted SQLite database

If `telesaved.db` becomes corrupted (service fails to start, logs show `database disk image is malformed`):

```bash
sudo systemctl stop telesaved

VAULT=/path/to/your/base_path

# Check integrity
sqlite3 "$VAULT/telesaved.db" "PRAGMA integrity_check;"

# Attempt recovery into a new database
sqlite3 "$VAULT/telesaved.db" ".recover" | sqlite3 "$VAULT/telesaved-recovered.db"
mv "$VAULT/telesaved.db" "$VAULT/telesaved.db.corrupt"
mv "$VAULT/telesaved-recovered.db" "$VAULT/telesaved.db"

sudo systemctl start telesaved
```

If recovery fails, restore from your last backup. Transcripts, tags, ratings, and watch-later history since the last backup will be lost; media files are unaffected.

## Moving to a new server

`telesaved-migrate` moves a whole library: the videos **and** everything TeleSaved knows about them. That covers metadata, tags, scores, embeddings, transcripts, people's tag decisions, raw scores, learned models, tag weights, thresholds and prompts, manual overrides, Trash, suggestions and the audit log. It also moves thumbnails, previews, scene images, audio, frames and Telegram metadata sidecars. Every file is copied with a SHA-256 checksum. Videos keep their library paths, so each file lands next to its data on the new server.

Both servers must run a TeleSaved version that includes `telesaved-migrate`. Upgrade the old server first if needed.

### 1. Check the old server

```bash
sudo telesaved-migrate check --out /mnt/transfer/telesaved-bundle
```

The check lists the videos, transcripts, decisions, models, trash items and users that will move. It also reports anything that would block the move or lose data:

- **Videos indexed by an absolute path** (blocking): these can't be placed on another server. Export with `--skip-absolute` to leave them out; the manifest lists them.
- **Missing files** (warning): their data moves, but the videos stay missing.
- **Unknown Telegram account** (warning): start TeleSaved once with Telegram connected, so it records which account it uses. Then the new server can tell whether it's the same account.
- **Space** (blocking): the bundle folder needs room for the whole library. Write it straight to the transfer disk or a mount of the new server.

### 2. Export

```bash
sudo telesaved-migrate export /mnt/transfer/telesaved-bundle
```

TeleSaved stops while the export runs and starts again afterwards. Anything downloaded after the export isn't in the bundle, so pause downloads before exporting if you'll keep the old server running. If the export is interrupted, run the same command again: it carries on and checks the files it already copied.

The bundle holds your users' password hashes, so keep it private. Its folder is created readable by root only.

**Exporting to an NFS share.** Most NFS servers map root to an unprivileged user (`root_squash`), so the export may not be allowed to lock down a folder that someone else owns. It then uses the folder only if the folder is already private. Otherwise it stops with "Cannot make … private" before writing anything. To fix it, do one of these:

- Name a folder that doesn't exist yet, inside one the mapped user can write to. The export creates it and owns it.
- On the file server, give the folder to the mapped user and make it private, for example `chown nobody:nogroup` and `chmod 700`.
- Export to a local disk and copy the bundle across with `rsync -a`.

### 3. Copy and verify

Copy the whole bundle folder to the new server, for example with `rsync -a`. Then, on the new server:

```bash
sudo telesaved-migrate verify /srv/transfer/telesaved-bundle
```

Every file's size and checksum is checked. `--quick` checks only that the files are there and the right size.

### 4. Import on the new server

Install TeleSaved and complete the setup page first. The new server's own settings decide where things go: the download directory, data folder and Telegram credentials. The new library must be empty; to combine the bundle with a server that already has videos, see [Merging into a running server](#merging-into-a-running-server).

```bash
sudo telesaved-migrate import /srv/transfer/telesaved-bundle --map-user jamie=jvillegas
```

- Files are placed and checked against their checksums before any data changes. A missing file, a corrupt file, or a different file already at the same path stops the import, and the new server is left as it was.
- `--move` moves files out of the bundle instead of copying them, which saves space when the bundle is on the same disk.
- Before the data goes in, the new server's previous data is backed up to `{base_path}/backups/` (it appears on the Backups page) and its `auth.json` to `{base_path}/backups/auth-pre-migration-*.json`.
- A report is written to `{base_path}/migration-import-*.json`.
- TeleSaved starts again when the import finishes.

### Different usernames

TeleSaved accounts and their source access move with the library:

- `--map-user OLD=NEW` (repeatable) gives the old user's source access to `NEW`. If `NEW` already exists on the new server, its access is added to theirs. Pending tag suggestions are renamed to match.
- A user who isn't mapped and doesn't exist on the new server is created from the bundle with the same groups, source access and password (LDAP and SSO users sign in through the directory as before). `--skip-users` creates no accounts; skipped users are listed so you can map them.
- Users already on the new server, including its admin, keep their accounts. Custom groups are added if missing.
- LDAP, SSO and other sign-in settings stay with each server and are never copied.
- The audit log keeps its original names, and the import adds a `migration.import` entry with the user map.

### A different Telegram account

By default the Telegram session isn't migrated. Sign the new server in with `sudo telesaved-telegram-login`, using the same account or a different one. To bring the old server's login instead, export with `--include-telegram-session` and import with `--telegram incoming` (see [Which Telegram login to keep](#which-telegram-login-to-keep)).

Every Telegram item in the bundle records which account downloaded it. The first time the new server connects to Telegram, it compares accounts and adds a `migration.telegram_account` entry to the audit log:

- **Same account:** nothing changes.
- **Different account:** message ids from Saved Messages, private chats and basic groups only make sense to the account that downloaded them. The new server forgets these "already seen" ids, so it won't skip new messages that happen to share an id. Its content checksums still stop a video already in the library from downloading again. Channel and supergroup ids are the same for every account, so they stay. The Telegram metadata backfill also skips the other account's Saved Messages and private-chat items, so it doesn't attach unrelated messages to them.
- **Unknown account** (the old server never recorded it): treated as different, which is the safe choice.

The new server's own system user (`telesaved`) owns the imported files, so the old server's user and group ids don't matter.

## Merging into a running server

`telesaved-migrate import --merge` combines a bundle with a server that already has its own library. Both libraries end up on the receiving server, each video still next to its data. Export and verify the bundle as in steps 1–3 above, then on the receiving server:

```bash
sudo telesaved-migrate import /srv/transfer/telesaved-bundle --merge --telegram keep
```

Without `--merge` (or `--replace`, which wipes the receiving library first), an import into a non-empty library is refused.

### How videos are matched

Each incoming video is compared with the receiving library by its SHA-256 checksum and its library path:

- **Already here** (same checksum, any path): the file isn't copied again. The receiving server's video keeps its tags and scores. It gains what it was missing from the incoming copy: empty metadata fields such as a transcript, an embedding, NudeNet signals or the audio language. People's tag decisions from the other server are added where this server has none, or only the AI's own label, for that tag.
- **Path taken by a different video:** the incoming video is renamed to `name__imported-<checksum>.ext` in the same folder. Its thumbnail, preview, scene images and Telegram sidecar are renamed with it, and its metadata records the old path in `merged_from_path`. The rename is listed in the report.
- **New:** copied at its own path, with all its data.

The receiving server's files are never overwritten. A derived file (thumbnail, frames) that would clash is skipped in favour of the receiving server's own.

### What else is combined

- **Settings:** tag weights, thresholds, prompts, tag details and source profiles are merged key by key; where both servers set the same key, the receiving server's value wins and the report lists it. Custom tags and sources are combined. Smart collections and automation rules are added; one whose id is already taken is added as `<id>-imported` with "(imported)" in its name. The download directory, privacy and learning settings stay the receiving server's.
- **Manual overrides, suggestions, Trash, content checksums and the audit log** are combined. Audit entries from the other server are prefixed `[merged]`, and a `migration.merge` entry records the import. Trash items with a clashing id get a new one.
- **Learned models and model proposals** stay the receiving server's. The incoming server's pending proposals aren't carried over. The report reminds you to **Retrain now** on AI Tag Studio → Learning, so the models learn from both servers' decisions.
- **Accounts** are handled as in [Different usernames](#different-usernames).

Before any data changes, the receiving server's data is backed up to `{base_path}/backups/`. A report is written to `{base_path}/migration-merge-*.json`.

### Which Telegram login to keep

A server signs in to one Telegram account. `--telegram` picks which one the merged server uses:

- **`--telegram keep`** (default): the receiving server keeps its own login. From the incoming server, only channel and supergroup "already seen" ids come over, because Saved Messages and private-chat ids only make sense to the account that downloaded them. Incoming items keep their account stamp, so the metadata backfill won't fetch the wrong messages for them.
- **`--telegram incoming`**: the merged server takes over the incoming server's login. Export with `--include-telegram-session` so the bundle carries the session file and its API id and hash. On import, the receiving server's session and `config.json` are backed up to `{base_path}/backups/telegram-session-pre-migration-*.session` and `config-pre-migration-*.json`, then replaced. The incoming login's seen ids all come over, and the receiving server's own Saved Messages and private-chat ids are dropped. Its own items are stamped with its old account, so the backfill skips them.

`--include-telegram-session` puts a live Telegram login in the bundle: anyone with the bundle can use that account. Keep it private, delete it after the import, and don't run both servers on the same session afterwards. Telegram may sign one of them out.

`--telegram incoming` also works for an import into an empty server, to move the login together with the library.
