# Troubleshooting

## Service logs

```bash
sudo journalctl -u telesaved -n 200 --no-pager
sudo journalctl -u telesaved -f
```

## Application logs

Adjust `{base_path}` to your configured vault path (default `/opt/telesaved/media`):

```bash
tail -200 {base_path}/telesaved.log
tail -200 {base_path}/whisper.log
```

## Missing Python modules

Verify the service uses the venv:

```bash
sudo systemctl show telesaved -p ExecStart -p Environment
sudo /opt/telesaved/venv/bin/python -c "from aiohttp import web; import telethon, whisper; print('OK')"
```

Reinstall dependencies:

```bash
cd /opt/telesaved
sudo ./scripts/install-telesaved-venv.sh
```

## NudeNet / AI pipeline fails

Verify NudeNet is installed in the venv:

```bash
sudo /opt/telesaved/venv/bin/python -c "from nudenet import NudeDetector; print('NudeNet OK')"
```

If not installed:

```bash
sudo /opt/telesaved/venv/bin/pip install nudenet>=3.4
```

NudeNet runs on CPU only by default. To confirm no GPU is being attempted:

```bash
sudo systemctl show telesaved -p Environment
# Should include: CUDA_VISIBLE_DEVICES=
```

## Whisper fails

Verify the binary:

```bash
sudo /opt/telesaved/venv/bin/whisper --help | head
```

Use CPU mode for older or unsupported GPUs:

```ini
Environment=TELESAVED_WHISPER_DEVICE=cpu
Environment=CUDA_VISIBLE_DEVICES=
```

If the Whisper CLI is broken:

```bash
cd /opt/telesaved
sudo ./scripts/repair-whisper-cli.sh
```

## Search does not find expected files

Try fielded search syntax:

```text
name:document_2026-03-19
date:2026-03-19
source:"Saved Messages"
duration:>5m
```

For taxonomy filters (v4.5.0+), use the **⚙ Filters** panel in the Library or the **✨ Ask AI** button.

If date or duration fields are missing, open Administration → Dashboard or reprocess the affected items to fill cached values.

## Missing durations

TeleSaved uses `ffprobe`. Confirm FFmpeg is installed:

```bash
ffprobe -version
```

## Video plays sound but no picture

TeleSaved keeps the original file untouched, so whether the original shows a picture depends on your browser. Phone recordings are often HEVC (H.265). Firefox can't decode HEVC, and Chrome decodes it only with hardware support, so those browsers play just the audio. Review Studio names the codec under the player and warns when no picture decodes.

**Browser playback copies** fix this on the server. For videos browsers can't always decode, TeleSaved makes a second copy in H.264, which every browser plays, and players use it automatically. The original stays the archived file. Copies are on by default for new downloads of such videos. Settings are under **Administration → System → Browser playback copies**:

- **Make copies for:** off, only videos browsers can't always decode (the default), or every video.
- **Encoder:** Automatic picks a working GPU encoder (NVIDIA NVENC, Intel Quick Sync or VA-API), else the CPU. A GPU is several times faster. VA-API and Quick Sync need a VA driver (`intel-media-va-driver` or `mesa-va-drivers`) and the `telesaved` user in the `render` group, which the package sets up. Restart the service after installing a driver, then press **Check again**.
- **Make copies for existing videos** queues a job that checks every video's codec, makes the missing copies, and removes copies of deleted videos.

In Review Studio, **Make a playable copy** encodes one video right away, whatever the setting. Copies live in `<data folder>/playback-copies/`. They can be deleted at any time and are rebuilt on demand, and `telesaved-migrate` doesn't carry them.

Without a copy, download the original and open it in a player such as VLC, or use a browser that decodes the codec (Safari, or Edge/Chrome on hardware with HEVC support). To check a file yourself:

```bash
ffprobe -v error -select_streams v:0 -show_entries stream=codec_name,pix_fmt -of csv=p=0 /path/to/video.mp4
```

## Setup wizard times out on step 2 (air-gapped / offline systems)

Step 2 of the setup wizard makes a live outbound connection to Telegram to validate your API credentials. On isolated or air-gapped networks this will time out after 10 seconds.

**Workaround:** Use the offline bypass:

1. Enter your **API ID** and **API hash** on step 2 (phone number not required for skip).
2. Click **"Skip validation (offline / air-gapped) →"** — the small link beneath the "Validate & Continue" button.
3. Continue through the vault path and admin account steps as normal.

Telegram sync will be unavailable until network access is restored. Jobs requiring Telegram will fail until the service can reach the Telegram API.

## tag_mappings.json not loading

The file must be valid JSON and must exist in `base_path`. Verify:

```bash
python3 -m json.tool {base_path}/tag_mappings.json
```

If missing, restart the service — it will be recreated with defaults.

## User locked out

"Too many failed sign-ins" means that address reached a [sign-in limit](../SECURITY.md#sign-in-limits). Wait for the time shown, or sign in from another device on a different address. Restarting the service also clears it. **Administration → Logs → Audit Log** shows which username and address were blocked. If it happens to several people at once behind a reverse proxy, set [`trusted_proxies`](CONFIGURATION.md#trusted_proxies).

If no password works:

Use a local emergency Admin account. If LDAP is misconfigured, local login remains available unless explicitly disabled. The setup wizard created the initial Admin account; use those credentials.

## LDAP users can't sign in after an upgrade

TeleSaved checks the LDAP server's certificate since the version after 5.2.2. Look for the reason in the log:

```bash
sudo journalctl -u telesaved | grep "LDAP login failed" | tail -3
```

- `CERTIFICATE_VERIFY_FAILED`: the certificate comes from an authority this server doesn't trust, or has expired. For your own authority or a self-signed certificate, set `ca_file`.
- `doesn't match any name`: the address in `server_uri` isn't a name in the certificate.
- `LDAP CA file not found`: there is no file at the `ca_file` path, or the service can't reach it.

[The LDAP server's certificate](USER_MANAGEMENT.md#the-ldap-servers-certificate) explains the settings. Sign in with a local Admin account to change them.

## Setup page asks for a setup code

Creating the first administrator needs a code from the server's log:

```bash
sudo journalctl -u telesaved | grep "Setup code:" | tail -1
```

The code changes each time TeleSaved restarts, so use the newest one. If the command shows nothing, look in `telesaved.log` in the data folder.

**If the server already had accounts, don't create a new one.** TeleSaved isn't finding its data. Check that the drive with the data folder is mounted and that `base_path` in `/opt/telesaved/config.json` is right and the file has no typing mistakes. Then run `sudo systemctl restart telesaved`.

## TeleSaved doesn't start: the accounts can't be read

If the log says `The accounts in …/auth.json can't be read`, the file that holds users and groups is damaged, or the service may not open it. TeleSaved then doesn't start, because without accounts it would look like a new server.

```bash
sudo journalctl -u telesaved.service -n 50 | grep "can't be read"
sudo ls -l /path/to/your/base_path/auth.json
```

- `Permission denied`: give the file back to the service with `sudo chown telesaved:telesaved` and its path.
- A line and column: correct the typing mistake there, often a missing or extra comma.
- `Expecting value: line 1 column 1` usually means the file is empty. Restore a copy from your own [backup](ADMINISTRATION.md#manual-backup-procedure). The metadata backups TeleSaved makes don't contain `auth.json`.

Then run `sudo systemctl restart telesaved`.

Without a copy, you have to create the accounts again: rename `auth.json`, start TeleSaved, and create the administrator with the [setup code](#setup-page-asks-for-a-setup-code).

## Web page doesn't open after changing bind_host

[`bind_host`](CONFIGURATION.md#bind_host) limits the addresses TeleSaved answers on. See what it says on the server:

```bash
sudo journalctl -u telesaved.service -n 50 | grep -E "listening on|Check|can't start"
ip -brief address
```

- `listening on 127.0.0.1`: only the server itself can open it. Add the server's network address.
- `this server doesn't have the address …`: correct the address. It may have changed if the server gets it from the router; reserve it there.
- `can't use port 8080`: another program, or a second copy of TeleSaved, is using the port.
- `config.json sets bind_host but can't be read`: the file has a typing mistake, often a missing or extra comma.

Correct `/opt/telesaved/config.json`, or remove `bind_host` to use all addresses again. Then run `sudo systemctl restart telesaved`.

## Forgotten privacy PIN

If someone is still unlocked as an administrator, set a new PIN under **Administration → System → Privacy PIN**. Otherwise turn the lock off on the server:

1. Stop TeleSaved: `sudo systemctl stop telesaved`
2. In `{base_path}/settings.json`, under `"privacy"`, change `"enabled": true` to `"enabled": false`.
3. Start it again: `sudo systemctl start telesaved`, then set a new PIN.

## Corrupted SQLite database

If the service fails to start and logs show `database disk image is malformed` or `SQLite error`:

```bash
VAULT=/path/to/your/base_path

# Check integrity first
sqlite3 "$VAULT/telesaved.db" "PRAGMA integrity_check;"

# Recover into a new database
sqlite3 "$VAULT/telesaved.db" ".recover" | sqlite3 "$VAULT/telesaved-recovered.db"
sudo systemctl stop telesaved
mv "$VAULT/telesaved.db" "$VAULT/telesaved.db.corrupt"
mv "$VAULT/telesaved-recovered.db" "$VAULT/telesaved.db"
sudo systemctl start telesaved
```

If recovery fails, restore from a backup. See the [Backup and Restore](ADMINISTRATION.md#backups) section in the Administration Guide for the full procedure.

## Service running as root (pre-4.5.0 installs)

Verify the service user after upgrading to 4.5.0:

```bash
sudo systemctl show telesaved -p User
# Should return: User=telesaved
```

If it still shows `root`, reinstall the `.deb` or manually update the service unit and run `systemctl daemon-reload && systemctl restart telesaved`.
