# Changelog

## Unreleased

- **Fixed: TeleSaved stopped answering for many seconds at a time.** Pages, videos and sign-ins had to wait whenever a new video was analyzed or the library was saved, and it was saved even while someone was only watching a video.
  - New videos are now analyzed in the background, one at a time. If you stop a sync, videos that are already downloaded are still finished.
  - A save now writes only what changed. In a test with 8,000 made-up videos, saving a playback position went from 14 seconds to 0.3 seconds.
  - `state.json`, the readable copy of the library, is now written once an hour and with every metadata backup, not at every save. TeleSaved itself uses the database, `telesaved.db`.

## 5.3.0 — Safe to share

**After upgrading:**

- Make a new metadata backup. Older ones may lack the last changes made before them.
- If you changed tag prompts, the bulk weight, playback copies or **Concurrent downloads**, set them again once. They were lost at every restart.
- If you use LDAP or single sign-on, check the list of users: people you had disabled could get back in.
- If your LDAP server's certificate comes from your own certificate authority or is self-signed, set `ca_file`, or LDAP users can't sign in.
- If TeleSaved is behind a reverse proxy or tunnel, set `trusted_proxies`, or all visitors count as one address.

**What changed:**

- **The web interface no longer needs the internet.** The browser used to download React and a compiler from unpkg.com, then compile the interface at every visit. TeleSaved now serves the interface itself, already compiled. It opens faster, works when the internet is down, and runs no code from another site.
  - After an upgrade, browsers pick up the new interface at the next visit, without clearing their cache.
  - The source is now `frontend/src/app.jsx`, and `npm run build` compiles it. The result is committed, so installing or packaging TeleSaved needs no Node.js. CI fails if it doesn't match the source.
- **The browser now enforces strict rules on every TeleSaved page.** It runs scripts and loads styles, images and video only from TeleSaved, and no other site can show TeleSaved inside its own pages. So a mistake in one page can't be used to run someone else's code. The rules are sent as security headers with every response, including files, redirects and errors.
  - If you show TeleSaved inside another page, such as a dashboard tile, that stops working. Link to it instead.
- **Password guessing is slowed down by address as well as by username.** Failed sign-ins used to be counted only by username, so someone could try many usernames freely, or lock you out by failing on purpose with yours.
  - 10 failures for one username from one address in 5 minutes block that username from that address only. 50 failures from one address block all password sign-ins from it. People already signed in aren't affected.
  - The sign-in page says how long to wait, and lockouts are written to the audit log.
  - If TeleSaved is behind a reverse proxy or tunnel, list it in the new `trusted_proxies` setting in `config.json` (see `docs/CONFIGURATION.md`). Otherwise all visitors count as one address.
- **New: lock TeleSaved with a PIN on a shared device.** Turn it on under **Administration → System → Privacy PIN**. The server has had a PIN lock for a while, but no page to set or enter the PIN, and only administrators could unlock.
  - After signing in, everyone enters the same PIN. TeleSaved locks again after 15 minutes without activity (you can change the time), at sign-out, or with **Lock** in the sidebar. A playing video counts as activity.
  - After 5 wrong PINs, that user has to wait 1 minute. Each further wrong PIN doubles the wait, up to 1 hour. Administrators can end their own wait with their TeleSaved password, but still need the PIN.
  - Scripts on the page can't read the cookie that keeps TeleSaved unlocked, and the unlock belongs to the user who entered the PIN.
  - While locked, user and password management is closed too, and source names are hidden.
- **New: choose which addresses TeleSaved answers on.** Set `bind_host` in `config.json`, or `TELESAVED_BIND_HOST`, to one or more of the server's addresses (see `docs/CONFIGURATION.md`). Do this before you let friends onto a network that reaches the server.
  - If you don't set it, TeleSaved answers on all addresses as before.
  - **Administration → System → Network addresses** shows the addresses in use.
  - If the server doesn't have an address you set, the log says so, and TeleSaved keeps trying it. A mistake never opens more addresses than you named: without one usable address, TeleSaved doesn't start.
- **Fixed: on a new server, resetting the scoring changed nothing until TeleSaved was restarted.** Tag weights and thresholds you had changed stayed as they were. The reset now restores the shipped values right away.
- **Fixed: the time a failed sign-in took showed whether the username exists.** Unknown usernames were refused at once, and existing ones only after the password was checked.
- **Fixed: saving the setup page removed other settings from `config.json`.** It now keeps settings it doesn't ask for.
- **Fixed: four settings were lost at every restart.** They worked until TeleSaved restarted, but were never written to `settings.json`, so they were missing from metadata backups too. This affects every version that has them, up to 5.2.2.
  - **What to do:** after upgrading, enter these again once if you had changed them:
    - your own prompts for tags (**AI Tag Studio**)
    - the bulk weight (**AI Tag Studio → Learning**)
    - browser playback copies: which videos get one, the encoder and the quality (**Administration → System**)
    - **Concurrent downloads** (**Administration → System**)
  - What the AI learned was not lost: the models are in the database and stayed in use. But after a restart the Learning page said that no model was trained yet, and the next retrain started again at version 1. The version and date now come back by themselves.
  - Restoring a metadata backup now also applies its **Concurrent downloads** setting at once.
- **Security fix: a damaged `auth.json` no longer makes TeleSaved forget its accounts.** If the file existed but couldn't be read, TeleSaved started like a new server, so the next visitor could create the administrator account. It now doesn't start, and the log says what is wrong with the file (see `docs/TROUBLESHOOTING.md`).
  - The setup page no longer replaces a damaged `auth.json` in the folder you choose. It shows the error instead.
- **Security: creating the first administrator now needs a code from the server.** Before, the first visitor of a server without accounts could create the administrator. That includes a server that lost sight of its accounts, for example because the data drive wasn't mounted or `config.json` was damaged.
  - The setup page asks for the code. To see it, run `sudo journalctl -u telesaved | grep "Setup code:" | tail -1` on the server. It changes each time TeleSaved restarts, until the first account exists.
  - Servers that already have accounts aren't affected.
  - While there are no accounts, videos and images are closed too. Before, anyone who knew a file's name could open it.
- **Security fix: the setup page's calls are closed once the first account exists.** Anyone who could reach the server could still use two of them without signing in. One showed the folders TeleSaved uses, and the other made the server connect to Telegram. Now only an administrator can use them.
  - If setup stopped halfway and the account already exists, sign in with it to continue.
  - The installation checks (`/api/install/checks`) show the same folders and are now only for administrators too. Before, every signed-in user could read them.
- **Security fix: disabled LDAP users can no longer sign in.** If you disabled someone in TeleSaved, their next LDAP sign-in worked anyway and enabled the account again. This affects every version with LDAP sign-in, 4.4.1 and later.
  - **What to do:** if you use LDAP, check the list of users after upgrading, and disable again anyone who shouldn't have access.
  - Signing in with another name for the same person, such as an email address, is refused too. Syncing a user from LDAP also leaves a disabled account disabled.
- **Security fix: disabled single sign-on users can no longer get back in with a new username.** If someone's username changed at the identity provider, TeleSaved created a new, enabled account for them, even when you had disabled the old one. This affects 4.5.16 and later.
  - **What to do:** if you use single sign-on, check the list of users after upgrading. If a person has two accounts and either one is disabled, they can no longer sign in. To let them in, delete the account they no longer use.
- **Security fix: a new password now signs that user out everywhere.** Before, changing a password left every open session signed in, including one that someone else had taken over. If you change your own password, only the browser you do it in stays signed in.
  - The user's PIN unlocks on other devices end too.
  - Disabling or deleting a user now ends their sessions at once. Before, an old session could work again after you enabled the account, or created a new one with the same name.
- **New: change passwords in the web interface.** Before, only administrators could change an existing password, and only through the API.
  - Everyone with a local account can change their own with **Change password** in the sidebar. It asks for the current password, and wrong ones count towards the sign-in limits.
  - Administrators can set a new one for a local user with **Set password** under **Administration → Users & Groups**.
  - Both are written to the audit log, without the password. Neither works while TeleSaved is locked with the PIN.
  - LDAP and single sign-on users change their password where it is kept. The API now refuses to set one for them; before, it saved a password that never worked.
- **Security fix: TeleSaved now checks the LDAP server's certificate.** With an `ldaps://` address, the connection was encrypted, but TeleSaved accepted any certificate. Someone on the network between the two servers could pose as the LDAP server and read passwords. This affects every version with LDAP sign-in, 4.4.1 and later.
  - **What to do:** if your LDAP server's certificate comes from your own certificate authority, or is self-signed, set `ca_file` in the LDAP settings (see `docs/USER_MANAGEMENT.md`). Until you do, LDAP users can't sign in. Local accounts still can.
  - The server address must be a name that is in the certificate, not an IP address.
  - An `ldap://` address without StartTLS is still not encrypted at all.
- **Fixed: LDAP with StartTLS never connected.** Every sign-in failed with `LDAP connection failed: None`, before any password was sent. It works now, with the same certificate check.
- **Fixed: metadata backups could miss the most recent changes.** SQLite first writes changes to a second file, `telesaved.db-wal`, and the backup left that file out. The copies made right before a restore had the same gap. This affects every version up to 5.2.2.
  - **What to do:** make a new backup after upgrading. Keep the older ones, but they may lack the last changes made before them.
  - If you copy the files yourself, use the new commands in `docs/ADMINISTRATION.md`. They include the second file.
- **Security fix: restoring a backup no longer removes entries from the audit log.** The log went back to the time of the backup, so a restore could hide what was done since then. Now the entries of both are kept, and the entry about the restore names the backup.
  - Fixed as well: a backup with a damaged database replaced the working one before the error was noticed. Now nothing changes.
- **Changes to the sign-in settings are now in the audit log.** It names the LDAP and single sign-on settings that changed, without passwords or secrets. Syncing a user from LDAP is logged too.
- **Fixed: deleting all exact duplicates could stop the whole server until it was done.** Only an administrator can start it, through the API. Every page and running download waited while it scanned the library. They now continue.
  - Right before each delete, TeleSaved checks that the copy it keeps is still there. If something changed since the scan, it skips that file and lists it under `skipped`.
- **Fixed: the setup wizard's fields are lined up under their labels.** They ran into each other on one line.
- **Tests:** every security claim in this changelog is now listed in `docs/SECURITY_TESTS.md` with the test that fails if it stops being true. Claims without a test got one, including LDAP sign-in, the audit log and backup downloads.

## 5.2.2 — Setup works on a new server

- **Fixed: the setup wizard can now be completed on a new server.** Servers that are already set up aren't affected.
  - It saved the settings before creating the admin account, but only an admin may save them, so the last step always failed. It now creates the account first. If saving then fails, for example because of the folder, you can correct it and try again, even after reloading the page.
  - After saving, it says how to connect Telegram and restart, then continues by itself. Before, it would have stayed on the last step.
  - The admin account is also written to the folder you choose. It was only in the folder TeleSaved started with, so it would have been missing after the restart. If the chosen folder already has accounts, they are kept.
  - Without a `config.json`, TeleSaved starts in `/opt/telesaved/media` if it can't write to its default folder. Before, it stopped before it could show the wizard.
- **Fixed: after a first `sudo telesaved-telegram-login`, the service can write to its Telegram session.** The command runs as root and left the new session file owned by root.
- **Fixed: "Create Account & Sign In" creates the account.** On a server with a `config.json` but no accounts, that page only tried to sign in, so it always failed.
- **Fixed: videos with `#`, `?` or `%` in their name now show their thumbnail and preview.** Their image addresses weren't escaped, so the browser cut them off at that character. Renaming a video in TeleSaved could put `#` or `%` in its name.
- **Tests:** a browser test now opens every page of the interface and fails on console errors, exceptions and failed requests. A sidebar page it doesn't know about fails it too.

## 5.2.1 — Security fix: only library media is served

**Upgrade if anyone besides you has an account on your server.**

- **Fixed: signed-in users could download TeleSaved's own files.** `/files/` served anything in the storage folder, and a path that isn't a video was treated as Saved Messages. So a user with access to Saved Messages or to all sources could download `auth.json` (accounts, password hashes, and the LDAP bind password if one is set), `telesaved.db`, `settings.json` and the logs. That includes the Manager group, which has all sources by default. Members of the Users group could do it only if they had been granted one of those. Nobody could do it without signing in.
  - **What to do:** upgrade. If someone you don't fully trust had such access, also have everyone with a local password change it, and change the LDAP bind password if you use LDAP. Treat every earlier release as affected.
  - `/files/`, `/playback/`, `/thumbs/`, `/previews/`, `/scenes/` and `/frame-preview/` now serve only videos in the library and the files made from them. That applies to administrators too.
- **Fixed: thumbnails, previews, scene images and frame strips could be checked against the wrong source.** TeleSaved guessed the video from the image's name, which fails for titles containing `__` and for every frame strip, and then fell back to Saved Messages. It now looks the owner up in the library. If two videos would share an image name, a user needs access to both. Users who couldn't see the frame strip of a video they have access to now can.
- Media routes answer `404 Not found` for a video the user has no access to, the same as for one that doesn't exist. Before, it was a 403. `/frame-preview/` answers 401 without a session, like the other media routes.

## 5.2.0 — Download several Telegram files at once

- **Concurrent downloads.** TeleSaved now downloads several Telegram files at once, **3 by default**. Before, the startup sync and Sources-page backfills waited for each file to finish before starting the next, so they downloaded one file at a time even with many sources. Only new messages arriving live could overlap, and those were capped at 2, a limit fixed in the code.
  - **Administration → System → Concurrent downloads** sets the limit, from 1 to 10. It applies at once, without a restart, and counts every download together: the startup sync, every backfill and new messages. The page also shows how many files are downloading and how many are waiting.
  - `TELESAVED_DOWNLOAD_CONCURRENCY` sets the starting value for an install that hasn't saved the setting yet.
  - The startup sync still scans sources one after another, but each source's files download side by side. The next source starts scanning while the last downloads finish. A scan only reads as many messages ahead as it can download.
  - **FloodWait:** a FloodWait during a download is now recorded like one during a source lookup. Downloads that haven't started are skipped until it passes, and the sync or backfill stops early. If Telegram asks TeleSaved to wait often, lower the setting.
  - A message that the live handler and a sync reach at the same moment is downloaded only once.
  - `GET /api/admin/system` returns `download_concurrency`, its allowed range, `downloads_active` and `downloads_waiting`. `POST /api/admin/system` accepts `download_concurrency`.

## 5.1.0 — Videos play with a picture in every browser

- **Browser playback copies.** Videos whose codec browsers can't always decode now play with a picture everywhere. TeleSaved makes a second, H.264 copy of such videos, and every player uses it: Review Studio, ▶ Open, ▶ Play and scene links. The original stays untouched and is still what downloads, search, AI analysis and `telesaved-migrate` use.
  - **On by default for new downloads**, but only for videos browsers can't always decode (HEVC/H.265, 10-bit H.264, MPEG-4 Part 2, WMV and the like). Other videos are left alone. Settings are under **Administration → System → Browser playback copies**: off, those videos only, or every video, plus encoder and quality.
  - **Encoders.** Automatic uses a working GPU encoder (NVIDIA NVENC, Intel Quick Sync or VA-API) and falls back to the CPU (libx264). Encodes run one at a time at low CPU priority. A failed GPU encode is retried on the CPU. Copies are capped at 1920 px on the longer side and start playing before they finish downloading.
  - **Existing videos:** **Make copies for existing videos** queues a `playback_copies` job that checks every video, makes the missing copies, and deletes copies of videos that are gone. In Review Studio, **Make a playable copy** encodes one video right away, whatever the setting.
  - Copies live in `<data folder>/playback-copies/`, are moved on rename, and are deleted on Trash. They are rebuilt when a video is restored.
  - New routes: `GET /playback/{path}` serves a copy with the same source grants as `/files/`. `POST /api/item/{path}/playback-copy` (`content.manage`) queues one. `GET`/`POST /api/admin/playback` (`system.admin`) read and change the settings. `GET /api/item/{path}/media` and item payloads gain `playback` and `playback_url`.
  - **Package:** the postinst adds the `telesaved` user to the `render` and `video` groups for GPU encoding. VA drivers are suggested (`intel-media-va-driver | mesa-va-drivers`, `vainfo`).
- **Fixed:** Review Studio no longer plays a video's sound over a silent black box without saying why. TeleSaved serves the original file and never converts it. Many phone recordings are HEVC (H.265), and Firefox, and Chrome without hardware HEVC support, can't decode that picture, so they play only the audio. Review Studio now detects when no picture decodes and says so, names the codec (for example "HEVC (H.265) 1920×1080"), and links the original for download. It also warns up front for codecs only some browsers decode, and shows the codec under every video.
  - New `GET /api/item/{path}/media` returns the original's container, video and audio codec, size and pixel format from `ffprobe`, and a `browser_support` of `ok`, `limited`, `unsupported` or `none`. It needs `library.view` and the user's source grants, like the item itself.

## 5.0.1 — Stop flooding Telegram with source lookups

- **Fixed:** TeleSaved no longer floods Telegram with source lookups. Before, every incoming message made it look up every configured source again. A source it could not reach was looked up on every message. That traffic could trip Telegram's rate limit for the whole account, so the owner could not even join a new group in the Telegram app.
  - A source that resolves is remembered until the service restarts.
  - A source that fails is tried automatically at most **5 times per service run**, with a growing pause between tries (30 s, doubling, up to 10 min). After the 5th failure TeleSaved stops trying it and logs one warning that says how to retry.
  - A Telegram FloodWait is always honoured. Nothing is resolved until it has passed, not even a manual retry. The startup sync and the metadata backfill stop early instead of moving on to the next source.
  - The Sources page shows when a source can't be reached, has hit the limit, or is waiting out a FloodWait. **Retry now** tries it once and resets its count. Adding a source and starting a backfill count as manual tries too. The API is `POST /api/sources/retry`, and `GET /api/sources` now returns `resolve_status` and `flood_wait`.

## 5.0.0 — AI Tag Studio complete: model proposals in Review Studio

- **AI Tag Studio phase 4: model proposals in Review Studio.** This is the last phase of the AI Tag Studio spec.
  - Each retrain proposes the tag changes that learning alone would make to AI-decided videos. Review Studio shows them under **Model proposal**, grouped per tag and direction.
  - You can approve or reject a whole group, unticking videos first, or decide one video at a time. Nothing changes a video's tags until a person approves.
  - Approving works like a manual tag edit: the video's tags become person-decided.
  - Every decision is training evidence for the next retrain. An approved add or a rejected removal counts as "has it"; an approved removal or a rejected add counts as "doesn't". One at a time counts fully, and a batch counts at the bulk weight.
  - The next retrain replaces pending proposals. Proposals never touch a video a person decided, never go against a person's label, and are limited to sources the reviewer can access.
  - Proposals live in a new `tag_proposals` table in the database. `telesaved-migrate` drops them for any video it leaves out, and a merge keeps the receiving server's.

## 4.7.2 — Export to NFS shares

- **Fixed:** `telesaved-migrate export` to an NFS share with `root_squash` no longer crashes with a `PermissionError` traceback. When it cannot make the bundle folder private, it uses the folder only if the folder is already private. Otherwise it stops before writing anything and says how to fix it.

## 4.7.1 — Man pages

- **Man pages.** The package installs section 8 man pages for the service and every command: `telesaved(8)`, `telesaved-telegram-login(8)`, `telesaved-repair-dependencies(8)` and `telesaved-migrate(8)`. They cover options, exit codes, files and every `TELESAVED_*` environment variable with its default. `contrib/apt-repo-sync` has `telesaved-apt-sync(8)`.
  - The build fails if a command has no man page, and tests fail if an option, subcommand, environment variable or default changes without its page.
- **`contrib/apt-repo-sync`**: `telesaved-apt-sync` runs on a self-hosted APT repository server and adds each new release from GitHub, after checking its SHA-256 and package fields, then re-signs the repository. It pulls, so it needs no self-hosted runner, inbound access or GitHub secret.
- Removed the broken `materialize-recovery` workflow and the leftovers of the 4.4.3 source recovery.

## 4.7.0 — Merge a library into a running server

- **`telesaved-migrate import --merge`** combines a bundle with a server that already has its own library. See Administration → Merging into a running server.
  - Videos are matched by checksum. A video already on the server isn't copied again, but gains the incoming copy's missing metadata, transcript, embedding and people's tag decisions. An incoming video whose path is taken by a different video is renamed `name__imported-<checksum>.ext`, with its thumbnail, preview, scenes and Telegram sidecar. The receiving server's files are never overwritten.
  - Settings, overrides, suggestions, Trash, checksums, accounts and the audit log are combined; where both servers set the same setting, the receiving server's value wins. Learned models stay the receiving server's until you retrain.
  - Without `--merge` or `--replace`, an import into a non-empty library is refused.
- **Choose which Telegram login to keep** with `--telegram keep` (default) or `--telegram incoming`. Export with `--include-telegram-session` to carry the old server's session and API credentials in the bundle. The receiving server's session and `config.json` are backed up before they're replaced, and "already seen" ids are pruned to match the login that's kept. Also works for an import into an empty server.

## 4.6.1 — Move a library to a new server

- **Fix: NudeNet signals and detected audio language were lost on every save.** `save_state()` deleted and re-inserted the whole `videos` table without the `ai_signals` and `audio_language` columns, so both reset to empty. It now upserts only the columns it owns and deletes only videos that left the library. NudeNet signals for a newly downloaded video, classified before its row existed, are now kept until the first save. On the first start after upgrading, `audio_language` is restored once from the Whisper language still kept in each video's transcript metadata, so no re-transcription is needed. Lost `ai_signals` cannot be restored that way: run a full rescore to get them back.
- **`telesaved-migrate`** moves a library with its files and data together: `check`, `export`, `verify` and `import`. See Administration → Moving to a new server.
  - **The bundle** is one folder. It holds the database (metadata, tags, scores, embeddings, transcripts, people's tag decisions, raw scores, learned models, suggestions, audit log), settings (weights, thresholds, prompts, sources, collections, rules), manual overrides, Trash and accounts. It also holds every video and derived file (thumbnails, previews, scenes, audio, frames, Telegram sidecars), each with a SHA-256 checksum.
  - **Import** places and checks every file before changing any data. It stops on a missing, corrupt or conflicting file, and backs up the new server's previous data first. Files go under the new server's own download directory at their library paths and are owned by the `telesaved` user.
  - **Different usernames:** `--map-user OLD=NEW` moves a person's source access and pending suggestions to their new name. Users missing on the new server are created from the bundle unless `--skip-users` is given. Sign-in settings (LDAP, SSO) stay with each server.
  - **Different Telegram account:** Telegram items record the account that downloaded them. When the new server first connects, it compares accounts. On a different account it forgets the Saved Messages and private-chat "already seen" ids, which name other messages there, keeps channel ids, and stops the metadata backfill from fetching the wrong messages. Content checksums still prevent re-downloading videos already in the library.
- TeleSaved now records which Telegram account it's signed in to, and stamps new downloads with it.
- Package: new `telesaved-migrate` helper; `export` and `import` stop the service while they run.

## 4.6.0 — AI Tag Studio, phase 3 (raw scores and a learned model per tag)

- **Spec:** the AI Tag Studio spec now ends at version **5.0.0**, which ships Phase 4 (proposals in Review Studio). Phase 3 is planned as 4.6.0. See `_bmad-output/specs/spec-ai-tag-studio/phases.md`.
- **Raw scores** (CAP-4). Every newly processed video stores its raw per-tag scores, with the feedback bias and learned part used at the time, in a new `video_raw_scores` table. Trash, restore, rename and backups carry them.
- **Weights apply instantly** (CAP-4). Changing a tag's weight now previews "+N gain, −M lose" and re-scores every video with raw scores in seconds, without reading frames. Videos processed before 4.6.0 are counted separately and still need a full rescore, with its estimate. Person-set tags never change. Going back to the old weight gives back the exact scores.
  - `POST /api/admin/tag-studio/tags/{tag}/weight/preview`. `POST …/weight` now applies, is refused (409) while a rescore runs, and is audit-logged with its counts.
- **A learned model per tag** (CAP-5). **Retrain now** on the new Learning tab trains a small NumPy model per AI-scored tag from people's decisions: one-by-one at full weight, bulk at the configured bulk weight (default 0.6). The AI's own `ai_inferred` labels are never used.
  - A tag needs 20 "has it" and 20 "doesn't" decisions. One decision in five is held out, and the model gets a share of the score (up to 80 %) only when it beats the prompts on those.
  - The learned share applies to newly downloaded videos only. Retraining and full rescores never change existing videos' tags; that is left to reviewed proposals in 5.0.0.
  - Models are stored in a new `learned_tag_models` table and versioned per retrain.
  - `GET /api/admin/tag-studio/learning`, `GET /api/admin/tag-studio/tags/{tag}/learning`, `POST /api/admin/tag-studio/learning/retrain`, `POST /api/admin/tag-studio/learning/settings` (bulk weight, 0.5–0.67). Retrains and setting changes are audit-logged.
- **Learning stats** (CAP-6). Each tag shows what it learned from (one-by-one and bulk, with the bulk weight), held-out agreement with prompts alone and with learning, and its share. The tag table shows a "% learned" chip.
- Docs: Administration (Learning, Weight), Configuration (`learning` settings, new tables), Features and the smoke test.

## 4.5.20 — AI Tag Studio, phase 2 (tune thresholds, weights and prompts)

- **Threshold preview and apply** (CAP-3). Click a tag in AI Tag Studio and drag its threshold over the confidence histogram to see "+N gain, −M lose", with the videos nearest the line. **Apply to library** re-tags every video from its stored score in seconds: no frames are re-read, and videos whose tags a person set never change. Gained tags get `ai_inferred` label rows.
  - `POST /api/admin/tag-studio/tags/{tag}/threshold/preview` and `POST /api/admin/tag-studio/tags/{tag}/threshold`. Both plan with the same function, so the preview counts are the applied changes. The apply is refused (409) while a rescore runs and is audit-logged.
- **Weights, honestly** (CAP-4, first part). `POST /api/admin/tag-studio/tags/{tag}/weight` saves the weight and says that existing videos need a full rescore, since stored scores already include the old weight and raw scores aren't stored yet. `GET /api/admin/tag-studio/rescore` estimates the rescore time from your last finished rescore, or a stated 20 s per video default.
- **Editable prompts** (CAP-15). Edit the phrases CLIP uses for a tag, or give a custom tag prompts so the AI can score it.
  - Saved in `settings.json` under `tag_prompts`; newly processed videos use them without a restart (`pipeline.set_prompts`). Existing videos keep their tags until a rescore.
  - **Estimate effect** scores each video's stored mean embedding with the old and new prompts. It's labelled approximate: real tagging averages per frame and adds YOLO adjustments.
  - Restore defaults per tag; deleting a custom tag drops its prompts. Edits are audit-logged.
  - `GET/POST/DELETE /api/admin/tag-studio/tags/{tag}/prompts`, `POST …/prompts/estimate`.
  - The pipeline now takes one prompt snapshot per video, so an edit mid-video can't break tagging, and YOLO bumps skip tags whose prompts were removed.
- **Scoring folded into the studio** (CAP-13). The separate Scoring screen is gone; old links open the studio's new **Scoring** tab with the full rescore (and its estimate) and the NudeNet threshold. Thresholds and weights are edited only per tag in the studio.
- **Fix:** restoring a backup replaced the weight and threshold settings, but the AI pipeline kept using the old ones until a restart. It now picks up the restored values (and prompts) immediately.
- **Fix:** the warning button style used by confirmations was never defined.
- Docs: Administration, Configuration, Features and the smoke test describe the studio instead of the Scoring screen.

## 4.5.19 — AI Tag Studio, phase 1 (see the AI; Review Studio records training labels)

- `APP_VERSION` → `4.5.19`; README, ROADMAP and sidebar badge updated.
- **AI Tag Studio, phase 1 backend** (spec: `_bmad-output/specs/spec-ai-tag-studio/`)
  - **New `telesaved/tag_studio.py`.** Pure functions behind three read-only endpoints, all `system.admin` and filtered by the requester's source grants:
    - `GET /api/admin/tag-studio/overview`: one row per tag, with:
      - videos carrying it, split into AI-decided and person-decided (manual override);
      - a 30-bin histogram and mean of the stored scores (0–1.5);
      - label counts per source and legacy tags with no label row;
      - weight, threshold and feedback bias, and whether the tag has CLIP prompts.

      The response also includes the pending suggestion count.
    - `GET /api/admin/tag-studio/tags/{tag}/videos`: a tag's videos sorted by score, or by distance from the threshold, filterable to tagged or untagged.
    - `GET /api/admin/tag-studio/migration`: how many AI tag assignments still lack a label row, and on how many videos.
  - **Review Studio decisions now become training labels.** Accept and the batch actions only saved a manual override; they never wrote `video_tag_labels`.
    - A single Accept writes the same labels as the item tag save.
    - Batch actions write the new `bulk_confirmed`, `bulk_added` and `bulk_corrected` sources, which learning will count at a reduced weight.
    - All three paths now share `record_tag_change_labels`.
  - **Merging a suggestion into a tag that doesn't exist is refused (400).** It used to approve the suggestion as a new tag, so a typo in the target added a near-duplicate. The target's spelling is matched case-insensitively.
  - **Suggestion list:** each suggestion now carries `thumb_url` and `video_exists`.
- **AI Tag Studio, phase 1 page.** Administration → Tag Management is now **AI Tag Studio**.
  - **Tags table:**
    - each tag's videos, split into AI-decided and set by a person;
    - a confidence histogram with the threshold marked;
    - threshold, weight, the edit nudge from recent corrections, and training labels from people (one-by-one vs bulk);
    - a "manual only" chip on tags with no CLIP prompts, which the AI never assigns.

    Click a tag to see its videos as thumbnails, sorted by confidence or by closeness to the threshold, filtered to tagged or untagged.
  - **Vocabulary:** create tags; edit label, group, color, hidden and locked; delete custom tags. The delete confirmation says how many videos lose the tag, and how many of those had tags set by a person.
  - **Suggestions:** a count badge, each suggestion's video thumbnail linking to its page, and **Merge into** as a dropdown of existing tags. It replaces the free-text prompt.
  - **Display mappings:** a table editor per signal group, replacing the raw JSON box. That box had the one-line `field` class, which fixed it at 38px, and an invalid-JSON check that never fired. Empty or duplicate values block saving with the reason shown.
  - **Prepare for learning:** shown only while legacy tags lack labels, with the count. It replaces the Legacy Migration tab, and reports how many labels it wrote.

## 4.5.18 — Faster package upgrades (unchanged Python venv is reused)

- `APP_VERSION` → `4.5.18`; README, ROADMAP and sidebar badge updated.
- **Package upgrades reuse an unchanged Python venv** — `install-runtime.sh` deleted and rebuilt `/opt/telesaved/venv` on every install, re-downloading torch, CLIP and every other wheel even when nothing had changed. It now stamps the venv with a fingerprint of the installer (which holds the pip, torch and CLIP pins), the runtime requirements, the Python minor version and the CPU architecture. On upgrade, if the fingerprint matches and the existing venv passes the same checks as a fresh build (`pip check`, imports, app syntax, Whisper CLI), the venv is kept and nothing is downloaded. Any change to those inputs, or a failed check, rebuilds it as before. `telesaved-repair-dependencies` always rebuilds, as does setting `TELESAVED_FORCE_RUNTIME_REINSTALL=1`. The first upgrade from 4.5.17 or earlier still rebuilds, because those venvs have no stamp yet.

## 4.5.17 — Video page tabs fixed (tag confidences, transcripts, scenes), release packages

- `APP_VERSION` → `4.5.17`; README, ROADMAP and sidebar badge updated.
- **Video page: Tags tab shows confidences** — Each applied tag shows its AI confidence, or "manual" when it has no score, and a new list ranks every AI tag score (`score_rows`), with the applied ones in bold. The edit box was a textarea with the one-line `field` class, which pinned it at 38px so the text spilled out. It is now a fixed 84px box that wraps and scrolls, with a running tag count. The Notes box on the Info tab had the same problem and the same fix.
- **Video page: Audio tab shows transcripts** — The tab checked for statuses the backend never sends (`none`/`done`/`error` instead of `not_analyzed`/`complete`/`failed`), so it showed nothing for every video. It now handles every audio and transcript status. A finished Whisper transcript shows with SRT/VTT download, an untranscribed video gets **Create transcript**, and it covers no audio track, Whisper unavailable or failed, and missing file, plus quality warnings. It no longer falls back to silence-detection ranges as if they were speech. The run buttons need `content.manage`.
- **Video page: Scenes tab thumbnails fixed** — `scene_timeline` is an object with a `scenes` list, and `frame_urls` entries are `{url, label}` objects. The tab read them as a plain array and as strings, so every image was `src="[object Object]"`. Scenes now show as a grid with title, start time and length, and clicking one plays the video from that point. A **Detect scenes** button runs detection (`content.manage`), and frame samples render.
- **Scene detection checks source access** — `POST /api/item/{path}/scenes` checked `content.manage` but not the user's source grants, unlike the GET route and audio analysis. It now refuses videos from sources the user can't see. Covered by `tests/test_item_detail_tabs.py`, which also pins the payload shapes each tab reads.
- **Releases carry the `.deb`** — New `release-package.yml` workflow: publishing a GitHub release builds `telesaved-ai_<version>_all.deb` from the release tag and attaches it with a `.sha256` checksum. It refuses a tag that doesn't match `APP_VERSION`. Run it by hand with a tag to attach the package to an existing release.

## 4.5.16 — OIDC single sign-on, Sources page controls, admin screen and packaging fixes

- **Old 4.4.3-2 builder removed** — `build-telesaved-deb-4.4.3-2.sh` is gone; `build-telesaved-deb.sh` is the only package builder.
- `APP_VERSION` → `4.5.16`; README, ROADMAP and sidebar badge updated. The sidebar's "What's new" link now points at `main` instead of the old recovery branch.
- **Debian package builder brought up to date and kept there** — `build-telesaved-deb.sh` had drifted from the app:
  - **Version:** it hard-coded 4.5.15 and rewrote `APP_VERSION` inside the packaged `app.py`, so an app version bump would have been undone. It now reads the version from `app.py` (`DEB_REVISION=-2` for a repackage) and ships `app.py` unmodified. The `start_client()` rewrite it also did is now just a check, because `app.py` already has that code.
  - **What gets copied:** it copied the whole source directory minus a fixed list of names. Built from the live `/opt/telesaved` (the default), that pulled in the service's `.cache` (model weights), `faiss_index.bin`, `tag_mappings.json` and any newer data file. It now copies an allowlist (`PACKAGED_PATHS`: `app.py`, `telesaved/`, `frontend/`, docs, scripts), and the leak check covers the whole tree instead of the top two levels.
  - **Dependencies:** `nudenet` was missing from the runtime requirements, so packaged installs had adult-content classification silently off. It is now installed, and a failed import only warns. `requests` is added to match `requirements.txt`.
  - **CLIP pin:** `requirements.txt` and `scripts/install-telesaved-venv.sh` now use the builder's CLIP commit `d50d76d…`, the one packaged installs actually run. The venv script no longer reinstalls CLIP unpinned after `requirements.txt` has pinned it.
  - **Checks:** the whole `telesaved/` package is now syntax-checked and confirmed present in the `.deb`, not just `app.py`. The Debian changelog follows the version and build date, and the stale 4.4.3-2 text is gone.
  - **Guards:** `tests/test_deb_builder.py` fails when an import, a packaged path, a requirement or the CLIP pin drifts. A new CI `deb-build` job builds the package on every pull request. `CLAUDE.md` records the rule.
- **Sources page: pick conversations, set download rules, backfill** — The 4.5.x Sources page could only add a source by typing its ID, and showed no per-source settings. It now restores what 4.4.2 had, rebuilt in the 4.5 style: a searchable picker of your Telegram conversations (from `GET /api/sources` `dialogs`) plus manual entry of `@username`, chat IDs and `t.me` links; per-source rules (active, download videos, startup history scan, auto-tag, only-since date, last-N-days window, min/max size, messages per scan, destination subfolder); which Telegram details to keep (metadata file, captions, sender, forwards, replies, reactions, optional source tag); **Backfill now** per source (`POST /api/admin/source-pipelines/run`, already-downloaded messages are skipped); and a Telegram-details backfill for existing videos. Edits are drafted and saved together; backfill uses the saved rules, so it is disabled while a source has unsaved changes. The 4.4.2 "Pipeline Mode" and "Media Filter" selectors are not brought back: no code reads `pipeline_mode`, and both media-filter choices behave the same. Stored values for both are kept on save.
- **Conversation picker explains an empty list** — `GET /api/sources` caught a Telegram error and then blanked it, so a failed dialog listing looked like having no conversations. `error` now says why.
- **Admins see permission-gated controls again** — Admin/Manager permissions are the wildcard `["*"]`, but the frontend checked `permissions.includes("tags.manage")`, which is false for `*`, so the Suggest Tag box was hidden from exactly the users who can use it (item page and Review Studio). A shared `hasPerm()` now honours `*`.
- **Review Studio explains each item** — The screen now shows why a video is in the queue (category with a plain-language explanation, priority, the backend's `review_reasons` and `suggested_action`), a playable preview, the exact tags *Accept* will lock in, the top AI scores, and an *Edit Tags* shortcut to the video page. *Accept* is disabled for missing files and untagged videos, and a summary line shows queue size, skipped count and per-category counts.
- **Rule-flagged items can leave the review queue** — Rule review flags were never cleared, and `review_reason_for_path()` reports them before checking the manual override, so after *Accept* or a tag edit a Rule Flag item came straight back to the top of the queue. Accept, tag save and the Studio batch tag actions now move the flags to `rule_review_resolved` (kept for audit). Covered by `tests/test_review_studio.py`.
- **`file_url` is URL-encoded** — `serialize_item` built `/files/<path>` unescaped, so a `#` or `?` in a filename truncated the URL for *Play*/*Open* links and the Review Studio player.
- **Admin and library screens render again** — The 4.5.x frontend read field names the backend never sent, so every screen except Library loaded blank. Each screen's `load()` now adapts the real payload: Dashboard (`library_stats`/`counts`/`jobs`), Jobs (`jobs.active` + `jobs.recent`, `title`/`kind`/`percent`), Review Studio (first of `items`), Users (`GET /api/auth/admin`; there is no `GET /api/auth/users`), Watch Later (`watch_later`), Downloads (`message_id`/`percent`, status `complete`), Trash (`trash_id`/`original_path`/`trashed_at`), Collections (`q` + `counts`), Logs (`lines`), Feedback (`history`), Tag mappings (`mappings`). Library's count read `total` instead of `total_items` and showed "0 videos".
- **Dashboard no longer returns 500** — `/api/admin/overview` referenced `device`, which moved to `telesaved/pipeline.py` in the modular refactor; it now reads `_pipeline.device`.
- **Data-loss bugs in admin actions fixed** — *Add Source* posted without a `sources` list, and `POST /api/sources` replaces the whole list, so adding one source reset the list to `["me"]`; it now resends every existing profile plus the new one, and refuses if the list has not loaded. *System → Save* sent `video_sources` from a text box, which would collapse the list into one malformed source once edited; System now edits only `auto_refresh` (dropdown) and `download_directory`. *Item → Personal → Save* loaded `personal_rating`/`personal_notes` (always empty) and so overwrote the rating with 0; it now loads `rating`/`notes` and saves notes through `POST /api/item/{path}/notes`.
- **Admin actions that silently did nothing** — Users *Disable* sent `{active:false}` (ignored; now `{disabled}`, with an Enable button); new users' role now maps to the `Admin`/`Manager`/`Users` groups; Watch Later could not be removed (no body → backend defaulted to `true`); Suggest Tag posted to `/api/tags/suggestions` with `path` (now `/api/tags/suggest` with `video_path`); suggestion *Merge* sent `canonical_tag` (now `merge_into`); Legacy Migration called `/api/tags/migrate` (now `/api/tags/migrate-labels`); Scoring rendered nested `weights`/`thresholds` as single number boxes (now a per-tag table plus NudeNet threshold) and *Reset Defaults* skipped its confirmation.
- **Screen payload contract tests** — `tests/test_screen_contracts.py` pins the keys each screen reads for 18 endpoints, so a rename on either side fails CI instead of blanking a screen.
- **Install fix: CLIP pin** — `requirements.txt` pinned `openai/CLIP@a9b99ef`, a commit that does not exist, so `pip install -r requirements.txt` failed. Pinned to the full SHA `d05afc436d78f1c48dc0dbf8e5980a9d471f35f6`.
- **OIDC single sign-on** — New identity backend: standard OpenID Connect Authorization Code + PKCE (S256) login, discovery-based and provider-agnostic; documented for Keycloak federating FreeIPA (`docs/OIDC.md`). Protocol code lives in `telesaved/oidc.py` (discovery + JWKS cache, single-use 10-minute `state`/nonce/PKCE store, `client_secret_basic` code exchange, full ID-token validation with PyJWT). New routes: `GET /api/auth/oidc/login`, `GET /api/auth/oidc/callback` (public), `GET/PUT /api/auth/oidc/settings` and `POST /api/auth/oidc/test` (`security.manage`; client secret is write-only with `__KEEP__`). IdP groups map to TeleSaved groups through a group-mapping helper now shared with LDAP. OIDC users get `auth_backend: "oidc"` and no password; a username owned by a local password account is refused, never merged. SSO accounts are bound to issuer + subject (a different issuer/subject for an existing username is `conflict`); existing LDAP accounts are linked only when the new `link_ldap_accounts` setting (default off) is on, after which their LDAP password login is refused. Each login is bound to the browser by a short-lived state cookie (login CSRF). `public_base_url` is required and is the only source of the redirect URI. `auto_create_users` defaults to **on**: every user who can sign in to the IdP client gets an account with `default_groups` (default `Users`), so restrict the Keycloak client or turn auto-create off. Signing out of TeleSaved does not end the IdP session. Local login stays available. Login page shows a "Sign in with SSO" button and `login_error` messages; new **Administration → Identity** tab. New dependency: `PyJWT[crypto]>=2.8`.
- **Source access leak fixed** — On 4.5.0–4.5.15, `/api/library`, the AI Librarian (`/api/librarian/ask`) and "similar items" (`/api/item/{path}/similar` and the item detail `similar` list) returned items from every source, regardless of the user's source grants. Files themselves were still protected (403), but titles, paths and tags leaked. All four now filter by source grants via `filter_items_for_request()`.
- **Collections > items no longer returns 500** — `collection_items()` referenced an undefined `request`; it now receives the request and filters by source grants.
- **Transcript downloads and other item sub-routes reachable again** — `GET /api/item/{path}` was registered before `/transcript.srt`, `/transcript.vtt`, `/similar` and `/audio`, and swallowed them, so the UI's subtitle download links failed. The detail route is now registered last; `tests/test_route_coverage.py` checks every route resolves to its own handler.
- **Route permission coverage test** — every registered route must be listed with its reviewed permission in `tests/test_route_coverage.py`, so a new route can't silently default to `library.view`.
- **Auth session cookie is `Secure` over HTTPS** — `telesaved/auth.py:make_auth_response` sets `Secure` on `telesaved_auth_token` when the request arrived over HTTPS, directly or through a TLS-terminating reverse proxy sending `X-Forwarded-Proto: https`. This restores the protection of the v4.5.7 fix, dropped in the v4.5.13 auth extraction (commit `1df2ce1`), without the v4.5.7 side effect: plain `http://SERVER_IP:8080` installs keep a non-Secure cookie, so browsers still send it back and login keeps working.
- **Automated test suite** — New pytest harness (`tests/`, `pytest.ini`, `requirements-dev.txt`) with characterization tests for `telesaved/auth.py`, the auth/RBAC middleware and route-permission map, and source ACL (`/files/`, `/thumbs/`, `/previews/`, `/scenes/`). Runs without ML dependencies or Telegram. GitHub Actions workflow `tests.yml` runs it on push/PR to `main`.
- **Local login fixed** — `POST /api/auth/login` returned 500 for every non-empty username on 4.5.13–4.5.15: `app.py` reads `_LOGIN_ATTEMPTS`, `_LOGIN_MAX_ATTEMPTS` and `_LOGIN_WINDOW_SECONDS`, which were never aliased from `telesaved.auth` after the extraction. Aliases restored; covered by HTTP login and lockout tests.

## 4.5.15 — Tier 2 Modular Refactor: Tier 2 COMPLETE (auth.py, jobs.py, sources.py)

- **`telesaved/auth.py` extracted** (v4.5.13) — LOCAL USERS / RBAC / SESSION / LDAP section (~323 lines, 22 functions) moved from `app.py` into `telesaved/auth.py`. `_bind(cfg)` at startup; forwarding aliases in `app.py`. All existing auth call sites unchanged.
- **`telesaved/jobs.py` extracted** (v4.5.14) — JOB / QUEUE CONTROL section (~264 lines, 16 functions + 5 globals) moved to `telesaved/jobs.py`. `jobs`, `job_lock`, `queued_job_ids`, `job_engine_state` aliased in `app.py`. Async job primitives (`wait_job_if_paused`, `run_tracked_blocking_job`, `job_worker_loop`) moved correctly. Task dispatch callables (defined after `_bind`) passed as lambdas.
- **`telesaved/sources.py` extracted** (v4.5.15) — VIDEO SOURCE HELPERS + DOWNLOAD / INGEST (~678 lines, 25 functions + `sem`) moved to `telesaved/sources.py`. Uses `_bind(cfg)` + `_bind_client(client)` pattern — `client` injected via a second call after `TelegramClient` is created in MAIN. `process_message` returns `(faiss_index, faiss_keys)`; forwarding alias updates app-scope globals. `apply_auto_rules_to_path` passed as lambda (defined after `_bind`). No Telethon import in `sources.py` — uses injected `utils` and `client`.
- **Tier 2 extraction complete** — All 8 planned modules extracted. `app.py` reduced from ~10,104 lines (pre-Tier 2) to ~8,385 lines.
- `APP_VERSION` → `4.5.15`; README, ROADMAP, ARCHITECTURE, sidebar badge updated.

## 4.5.12 — Tier 2 Modular Refactor: pipeline.py extracted

- **`telesaved/pipeline.py` extracted** — All 23 AI/ML pipeline functions and the model-setup block (CLIP, YOLO, NudeNet, frame extraction, preview generation, scene/timeline detection, embedding, tagging, FAISS, search) moved from `app.py` (lines 2743–3514, 772 lines) into a new purpose-built module. `app.py` calls `_pipeline._bind(cfg)` at startup and holds 1-line forwarding aliases; all downstream call sites are unchanged (AD-4, AD-5 compliance). ML imports (`torch`, `clip`, `PIL.Image`, `ultralytics.YOLO`, `numpy`, `faiss`) removed from `app.py`.
- **`reprocess_file()` return-value change (internal)** — The pipeline version now returns `(faiss_index, faiss_keys)` so the caller can update its own app-scope globals. The forwarding alias in `app.py` handles this transparently; no external callsite is aware of the change.
- **`reprocess_all_files_job()` and `reprocess_selected_files_job()` kept in `app.py`** — Both are `async` and use job primitives; per AD-5 pipeline.py is sync-only. They call `_pipeline.reprocess_file()` via the forwarding alias.
- **ARCHITECTURE.md updated** — `pipeline.py` marked ADOPTED; stale entries corrected (FAISS disk persistence note, `app.py` line count, AD-4 status).
- `APP_VERSION` → `4.5.12`; README, ROADMAP, sidebar badge updated.

## 4.5.11 — Admin audit log

- **Admin audit log** — New `audit_log` SQLite table (created by `CREATE TABLE IF NOT EXISTS` — no version bump). `telesaved/state.py` exposes `append_audit_log(actor, action, detail)` (best-effort, warning-only on failure) and `get_audit_log(limit)`. 15 admin routes instrumented: user create/update/delete, group create/update/delete, source ACL update, system settings, scoring update/reset, library reprocess, tag create/delete, backup create/restore.
- **`GET /api/admin/audit-log`** — New endpoint, requires `system.admin`. Returns entries newest-first; supports `?limit=` (1–1000).
- **Audit Log tab in Admin → Logs** — Third tab added to `AdminLogs` component alongside "System Logs" and "Feedback". Renders a table with When / Actor / Action / Detail columns. Lazy-loads on first click; Refresh button re-fetches.
- `APP_VERSION` → `4.5.11`; README, ROADMAP, sidebar badge updated.

## 4.5.10 — Tier 2 Modular Refactor: state.py extracted

- **`telesaved/state.py` extracted** — The entire `# SQLITE STATE BACKEND` section (419 lines) moved into a purpose-built module. Owns the six shared in-memory globals (`tags`, `scores_store`, `embeddings_store`, `metadata_store`, `state_ids`, `state_hashes`) and all SQLite I/O. `app.py` calls `_state._bind(cfg)` at startup and holds 1-line forwarding aliases; all ~390 downstream call sites are unchanged (AD-1, AD-3 compliance).
- **AD-3 route-handler cleanup** — Six raw `sqlite_connect()` calls in tag-suggestion route handlers replaced with typed helpers in `state.py`: `suggest_tag()`, `list_suggestions()`, `get_suggestion()`, `set_suggestion_status()`, `export_tag_labels()`.
- **Backup restore uses `_state._rebind()`** — The 12-line manual `.clear()/.update()` block in `restore_from_backup()` replaced with a single `_state._rebind(restored_state)` call (AD-1: state mutation goes through `state.py` only).
- **`ARCHITECTURE.md` updated** — Tier 1 marked COMPLETE; Tier 2 extraction order added with `state.py` marked ADOPTED; Tier 2 next steps (`pipeline.py`, `auth.py`, `jobs.py`, `sources.py`) listed.
- `APP_VERSION` → `4.5.10`; README, ROADMAP updated.

## 4.5.9 — FAISS disk persistence + reliability fixes

- **FAISS disk persistence** — The semantic-search index is now checkpointed to disk (`faiss_index.bin` + `faiss_keys.json` in `base_path`) immediately after every successful rebuild. On startup the index is loaded from these sidecar files instead of being rebuilt from scratch, eliminating the O(n) startup cost at large library sizes. The cache is validated on load (key count, vector count, and membership against `embeddings_store`); any mismatch falls back to a clean rebuild. The sidecar is invalidated before backup restore so a post-restore restart always reflects the restored data.
- **Restore pipeline FAISS cache invalidation** — `restore_from_backup()` now calls `_invalidate_faiss_cache()` before rebuilding the index, preventing a pre-restore sidecar from being loaded on the next startup.
- **`normalize_permission_list()` no longer adds a `library.view` fallback** — Returns an empty list for empty/invalid input. Callers that need a minimum grant must add it explicitly. Preserves a correct "no access" state for future SSO/OIDC zero-permission group sync.
- **Session eviction cap on `create_auth_session()`** — Cleanup now runs only when `AUTH_SESSIONS` exceeds 1,000 entries, preventing a full dict walk on every login under normal load.
- **Privacy session eviction cap on `create_privacy_session()`** — Same pattern: cleanup triggered only above 500 tokens.
- **`delete_all_exact_duplicates()` job-lock wrap** — Holds `job_lock` across the full plan→execute cycle so a concurrent sync job cannot move files between the duplicate scan and the delete.
- **`setup_status_payload()` and `/api/health` evaluate config live** — `TELEGRAM_CONFIGURED` is frozen at module import time and returned stale `True` after the wizard completed config without a restart. Both now evaluate `api_id and api_hash and not CONFIG_MISSING` inline.
- `APP_VERSION` → `4.5.9`; README, ROADMAP updated.

## 4.5.8 — Tier 2 Modular Refactor + Backlog Sweep

- **`telesaved/audio.py` wired** — `_audio._bind()` added at startup; all 26 functions in the AUDIO INTELLIGENCE HELPERS section replaced with 1-line forwarding aliases. `app.py` shrinks from 11,232 → 10,370 lines (−862 lines of implementation). `_audio._bind()` correctly placed after SERIALIZERS so `serialize_item` is defined before it is passed as a dependency.
- **`migrate_legacy_tag_labels()` AD-1 fix** — Added optional `tag_map` parameter. Function no longer reads the `tags` global directly; callers (including future `telesaved/state.py`) can pass the dict explicitly. Backwards compatible: defaults to the module-level `tags` global.
- **`collect_file_metadata()` inline `save_state()` removed** — The inline `save_state()` call that fired on every library sort request for items missing a cached duration has been replaced with an explanatory comment. Duration is written to the in-memory `metadata_store` dict (same net effect) and persisted by the next write-triggered `save_state()` call. Eliminates a full-library SQLite rewrite per missing-duration item on every page load.
- **`_check_bound()` guard in `telesaved/serializers.py`** — All 9 public serializer functions now call `_check_bound()` on entry. Raises `RuntimeError` with a clear message if `_bind()` has not been called, instead of a confusing `KeyError` deep in the call stack.
- **`openai-whisper` upper-bound pin** — `requirements.txt` now pins `openai-whisper>=20231117,<20260101` to prevent a future breaking release from silently changing the transcript segment schema.
- **CLIP pinned to commit SHA** — `git+https://github.com/openai/CLIP.git@a9b99ef` — prevents a HEAD-breaking change from silently entering the install.
- **WatchLater and Personal pages get skeleton loaders** — Both pages now show the same 8-card pulsing grid skeleton as LibraryPage during load, instead of a plain `Loading…` text string.
- **Jobs page progress percentage label** — Progress bar now shows `{n}%` label alongside the bar when `job.progress` is not null.
- **"What's new" changelog link in sidebar** — User block now includes a `📋 What's new in v4.5.8` link pointing to the CHANGELOG on GitHub.
- `APP_VERSION` → `4.5.8`; sidebar badge, README, ROADMAP, SMOKE_TEST updated.

## 4.5.7 — Ship-blocker Security + UX Fixes

- **Session cookie `secure=True`** — `make_auth_response()` now sets `secure=True` on the auth session cookie. Previously `secure=False` meant the cookie was transmitted in plaintext on the inner hop of a TLS-terminating reverse proxy. Closes the LAN session-hijacking risk.
- **Login rate limiting** — `POST /api/auth/login` now enforces a sliding-window lockout: ≥10 failed attempts within a 5-minute window returns `429 Too Many Requests` with a clear error message. Counters reset on successful login. In-memory only (resets on restart) — sufficient for the self-hosted single-process deployment model.
- **Privacy token URL leak closed** — `privacy_token_from_request()` no longer accepts the token via URL query string. Query-string tokens leak through server logs, browser history, and Referer headers. Header (`X-Telesaved-Privacy-Token`) and cookie (`telesaved_privacy_token`) branches retained.
- **Watch Later button state fixed** — The "🕐 Watch Later" button in `ItemDetailPage` now correctly uses `btn-primary` when the item is in Watch Later and `btn-secondary` when it isn't. Previously both branches evaluated to `btn-secondary`, giving no visual feedback on queue state.
- **`window.confirm()` replaced with `ConfirmModal` in all 7 locations** — `ConfirmModal` gains optional `confirmLabel` and `confirmClass` props for non-delete confirmations. Replaced: Clear Override (Tags tab), Bulk delete (LibraryPage), Delete collection (CollectionsPage), Empty Trash (TrashPage), Tag migration (AdminTagManagement), Reset scoring (AdminScoring), Delete user (AdminUsers).
- Smoke test package and install references updated to `4.5.7`.
- `APP_VERSION` → `4.5.7`; sidebar badge, README, ROADMAP updated.

## 4.5.6 — Tier 1 Modular Refactor: Serializers extracted

- **`ARCHITECTURE.md` created** — Formal architecture spine documenting the layered-monolith → modular-monolith transition paradigm, 7 architectural decisions (AD-1 through AD-7), module dependency diagram, consistency conventions, current and target directory layout, Tier 1 extraction order, and deferred decisions. This is the build contract for all future module work.
- **`telesaved/` package created** — `telesaved/__init__.py` establishes the package. All subsequent module extractions land here.
- **`telesaved/serializers.py` extracted** — The entire SERIALIZERS section (350 lines of implementation) moved out of `app.py` into a purpose-built module. Functions: `serialize_item`, `score_rows`, `similar_video_items`, `tag_summary_for_paths`, `source_summary_for_paths`, `cluster_label_from_paths`, `normalized_embedding_map`, `cosine_similarity`, `build_visual_cluster_report`, `build_item_detail_payload`. Uses a `_bind()` dependency-injection pattern at startup — no circular imports, no import of `app.py`, all existing call sites in `app.py` unchanged via forwarding aliases.
- `app.py` shrinks from 11,524 → 11,232 lines (−292 lines of implementation). All forwarding aliases are 1-line pass-throughs.

## 4.5.5 — Medium-Priority Gap Fixes

- **RBAC smoke test section** — `docs/SMOKE_TEST.md` now includes a full Section 10 (RBAC and permissions) with sub-sections for Viewer, Manager, and Source ACL. Covers 15 concrete test cases: API 403 checks for unpermitted actions, Manager vs Admin boundary, source-scoped library filtering, and thumbnail/file 403 for restricted sources. Section numbering updated: Limp mode → §11, Upgrade → §12. Release gate updated to require RBAC section pass on auth-touching releases.
- **Safe-path audit complete** — `api_admin_backups_download` was the remaining route where `safe_join()` lacked a `try/except ValueError` guard. Now returns 403 on traversal attempts, matching all other static-serving routes.
- **Air-gapped / offline setup wizard** — Step 2 now has a secondary "Skip validation (offline / air-gapped) →" button (muted, below the primary Validate button). Requires API ID and hash to be filled; advances to step 3 without the Telegram round-trip. Documented in `docs/INSTALLATION.md` (new "Air-gapped or offline installation" subsection) and `docs/TROUBLESHOOTING.md` (new "Setup wizard times out on step 2" section).
- `APP_VERSION` → `4.5.5`; sidebar badge, README, ROADMAP, INSTALLATION.md updated.

## 4.5.4 — High-Priority Security + Reliability Fixes

- **SRI integrity attributes** — All three CDN scripts (React 18.3.1, ReactDOM 18.3.1, Babel Standalone 8.0.4) pinned to exact versions with `integrity="sha384-…"` and `crossorigin="anonymous"`. Browser will refuse to execute any tampered or substituted script. Closes the supply-chain / CDN-outage risk.
- **Safe-path hardening** — `/previews/` and `/thumbs/` static-file routes now wrap `safe_abs_path()` in `try/except ValueError` (matching the existing pattern on `/files/` and `/scenes/`). Path traversal attempts now return 403 instead of an unhandled 500.
- **FAISS rebuild warning** — `build_faiss_index()` now emits a `WARNING` log when the index holds >5,000 vectors, reminding operators that rebuilds are in-memory only and take longer at scale. Startup log also announces the embedding count before the rebuild begins.
- **Auth error state** — `checkAuth()` now retries twice (2-second delay between attempts) before giving up, so a backend that is still starting doesn't immediately drop the UI to login. After retries are exhausted, a new `"error"` app state renders a "Cannot connect to TeleSaved" screen with a **Retry** button and the actual error message, rather than silently falling through to the login page.

## 4.5.3 — P1 Stabilisation + Gap Fixes

- Fixed `api()` helper to throw `AuthError` on 401 responses instead of silently returning the error body; `App()` now catches `AuthError` in `checkAuth()` and the connectivity poller and redirects to the login screen.
- Added hash-based URL routing: `parseHash()` / `buildHash()` helpers; browser back/forward now works via `popstate` listener; deep-linking to `#/item/PATH`, `#/admin/TAB`, `#/watch-later`, etc. restores the correct view on refresh.
- Fixed `onError` infinite reload loop in `ListRow` image tag (same pattern as the earlier `VideoCard` fix — `setSrc("")`).
- Removed dead `speakerColors` array from `AILibrarian` component.
- Removed dead sort props (`sortBy`, `setSortBy`, `sortDir`, `setSortDir`) from `ListRow` signature and all call sites.
- Added segment count limit (max 5,000) and per-segment text length limit (max 10,000 chars) to `POST /api/item/{path}/audio/transcript` to prevent DoS via oversized payloads.
- Added per-item in-flight lock on `POST /api/item/{path}/audio/analyze` to prevent duplicate concurrent Whisper/AI jobs on the same file.
- Added exponential backoff (max 5 min) to frontend connectivity poller so a slow or restarting backend is not hammered.
- Added item-not-found / deleted-item error state in `ItemDetailPage`: if the backend returns 404, a clear "Item not found" message is shown with a back button instead of a broken panel.
- Single-sourced `APP_VERSION` — bumped `app.py` to `4.5.3`; README, INSTALLATION.md, and ROADMAP all updated to match.
- Updated `docs/ROADMAP.md`: added v4.5.3 row; replaced completed items in recommended priorities with accurate next-up backlog (FAISS persistence, CDN vendoring, backup/restore 2.0, etc.).
- Added hardware and resource requirements section to `README.md` and `docs/INSTALLATION.md`.
- Added SQLite backup and recovery procedures to `docs/ADMINISTRATION.md` and `docs/TROUBLESHOOTING.md`.

## 4.5.2 — P0 Smoke Test + Transcript Save Endpoint

- Added `POST /api/item/{path}/audio/transcript` backend endpoint. Accepts edited `segments` list, validates each entry has a `text` field, writes back to `metadata_store`, rebuilds `transcript_text` and `transcript_script`, and immediately persists to SQLite. Transcript edits now survive restarts.
- Removed "Saved locally (server endpoint pending)" warning from `TranscriptView` — save errors now surface as proper error toasts.
- Added `docs/SMOKE_TEST.md` — comprehensive 11-section manual smoke test checklist covering install, wizard, auth, sources, AI pipeline, audio intelligence (including transcript save), library UX, AI Librarian, all pages, limp mode, and upgrade validation.

## 4.5.1 — AI Librarian + Audio Intelligence 2.0

- Added AI Librarian UI: **✨ Ask AI** button in the Library topbar opens a slide-in panel with natural-language search powered by `/api/librarian/ask`. Pre-loaded example prompts, conversation history, inline result rows, and filter explanation chips.
- Upgraded Audio tab to Audio Intelligence 2.0: segmented transcript view with timestamp · speaker · text per segment. Colour-coded speaker badges (S1–S4). Native or heuristic speaker mode labelled. Language, duration, and segment count metadata row.
- Added inline transcript editor: double-click any segment to edit text, commit with Enter, save all edits at once.
- Added plain text / segmented view toggle in the Audio tab.
- Stabilization: SetupWizard now calls `/api/auth/bootstrap` separately after `/api/setup/save` to correctly create the admin account.
- Stabilization: Connectivity banner correctly checks for `"online"` (actual backend value).
- Stabilization: `VideoCard` image `onError` clears src to prevent infinite reload loop.
- Documentation: full audit and update of all docs to v4.5.0; `ACCESS_CONTROL.md`, `USER_MANAGEMENT.md`, `TROUBLESHOOTING.md`, `TELEGRAM_SOURCES.md`, `SOURCE_SYNC.md` all updated. `epics.md` and `SPEC-phase1-foundation-classification.md` marked complete.

## 4.5.0 — Foundation + Classification Core

- Added browser-based 4-step setup wizard (Welcome, Telegram credentials with live validation, vault path, admin account). No terminal required for first-run configuration.
- Added NudeNet adult content classifier integrated into the AI pipeline. Produces structured `ai_signals`: scene composition, performer presentations, production type, POV, setting.
- Added configurable NudeNet confidence threshold (default 0.5, range 0.1–0.95) in Admin → Scoring.
- Added `ai_signals` JSON column and `audio_language` indexed column on the `videos` table (schema version 2).
- Added `video_tag_labels` table with `label_source` values: `ai_inferred`, `user_confirmed`, `user_corrected`, `user_added`.
- Added controlled act-tag vocabulary (Admin and Manager managed). Seed vocabulary: Oral, Anal, Vaginal, Handjob, Fingering, Bondage, BDSM, CNC, Watersports, PnP, Creampie, Squirting, Toys, Strap-on, Threesome, Gangbang, Orgy.
- Added user tag suggestion flow: inline single-tap input in Review Studio, Admin approval queue with approve/reject/merge actions.
- Added legacy tag migration assistant in Admin → Tag Management.
- Added `tag_mappings.json` in `base_path` for user-editable AI signal → display tag mappings.
- Added SRT and VTT subtitle export endpoints and detail-page buttons for transcribed videos.
- Stored Whisper-detected language as indexed `audio_language` column; filterable in advanced search.
- Added taxonomy search filters: scene composition, performer presentation, production type, setting, POV, language, and act tags.
- Added limp mode: auto-pauses Telegram-dependent jobs when internet is unreachable, connectivity banner in UI, auto-resumes on reconnection.
- Completed full frontend redesign: new dark palette, 240px sidebar, full-page ItemDetailPage with 5 tabs (Tags, Audio, Scenes, Similar, Info), grid/list library view, all admin pages.
- Service now runs as dedicated non-root `telesaved` system user; `.deb` service unit uses venv Python.
- Added `HOME` and `XDG_CACHE_HOME` environment variables to service unit and postinst script.
- Bumped `SQLITE_SCHEMA_VERSION` to 2. All schema changes applied by startup migration — no manual DB surgery required.

## 4.4.2 — Advanced Granular Search

- Added advanced metadata and natural-language search.
- Added filters by filename/path/prefix, date/date range, duration, source, tags, personal state, favorite, rating, watched, watch-later, and file status.
- Preserved hybrid semantic search behavior with CLIP/FAISS.

## 4.4.1 — LDAP Identity Backend

- Added LDAP login backend, LDAP test, group mapping, and user sync/import support.

## 4.4.0 — User Management, RBAC, and Source ACL

- Added local users, groups, permissions, login/logout, Admin bootstrap, and source access control.

## 4.3.x — Library Experience and Audio Quality

- Added Visual Library Map, favorites, ratings, personal states, command palette, timestamped transcript display, and Whisper quality improvements.

## 4.2.0 — Cleanup, Review, and Duplicate Intelligence

- Added Guided Cleanup Studio, Review Studio, advanced duplicate confidence scoring, and exact duplicate cleanup.

## 4.1.0 — Source and Telegram Intelligence

- Added Source Pipelines 2.0 and Telegram metadata preservation.

## 4.0.0 — Platform Foundation

- Added persistent job engine, first-run/admin foundations, and platform hardening.
