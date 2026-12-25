# Configuration

TeleSaved reads `/opt/telesaved/config.json` by default. On first launch, the browser-based setup wizard writes this file automatically. The safe template is `config.example.json`.

```json
{
  "api_id": 123456,
  "api_hash": "replace_with_your_telegram_api_hash",
  "base_path": "/mnt/rda1/.vault/telesaved",
  "bind_host": [],
  "trusted_proxies": []
}
```

## bind_host

The addresses of this server on which the web interface answers, always on port 8080. The default is empty: all IPv4 addresses. Limit it before you let anyone else onto a network that reaches the server:

```json
"bind_host": ["192.168.1.10", "127.0.0.1"]
```

- `ip -brief address` lists the server's addresses. Include the one you use yourself, or you can't open TeleSaved any more. **Administration → System → Network addresses** shows it.
- Use `127.0.0.1` for a reverse proxy or tunnel on the same machine that connects to `http://127.0.0.1:8080`. A tunnel that gives people a route to the server's network address needs that address in the list.
- One address can also be written as text: `"bind_host": "192.168.1.10"`. Host names don't work. `0.0.0.0` means all IPv4 addresses and `::` all IPv6 addresses.
- Without `bind_host` in `config.json`, the environment variable `TELESAVED_BIND_HOST` is used, with commas between addresses.

Restart the service after a change. This setting chooses the server's own addresses, not who may connect: everyone who can reach a listed address gets the sign-in page. Use a firewall to limit it to certain devices.

If the server doesn't have one of the addresses, for example because a tunnel isn't up yet, TeleSaved opens the others and tries again every 30 seconds. If it can't open any, it doesn't start, and the log says why. It never falls back to all addresses. See [Troubleshooting](TROUBLESHOOTING.md#web-page-doesnt-open-after-changing-bind_host).

## trusted_proxies

TeleSaved counts failed sign-ins by the address they come from (see [SECURITY.md](../SECURITY.md#sign-in-limits)). Behind a reverse proxy or tunnel, every visitor seems to come from the proxy's address, so they share one count.

To count visitors separately, list the proxy's address and restart the service. TeleSaved then takes the visitor's address from the `X-Forwarded-For` header, which the proxy must set. For a proxy or Cloudflare Tunnel on the same machine:

```json
"trusted_proxies": ["127.0.0.1", "::1"]
```

Entries are addresses or ranges such as `10.0.0.0/24`. The default is empty: the header is ignored, because anyone who can reach TeleSaved directly could make one up. List only proxies you run. An invalid entry is ignored and named in the log.

## Important paths

| Path | Purpose |
|------|---------|
| `/opt/telesaved/` | Application root |
| `/opt/telesaved/frontend/index.html` | Web page |
| `/opt/telesaved/frontend/static/app.css` | Styles |
| `/opt/telesaved/frontend/static/app.js` | Compiled React interface |
| `/opt/telesaved/venv/` | Python virtual environment |
| `{base_path}/telesaved.db` | SQLite metadata database |
| `{base_path}/telesaved.log` | Application log |
| `{base_path}/whisper.log` | Whisper analysis log |
| `{base_path}/auth.json` | User and session data |
| `{base_path}/jobs.json` | Job queue state |
| `{base_path}/tag_mappings.json` | AI signal → display tag mappings (user-editable) |
| `{base_path}/trash/` | Trashed items |
| `{base_path}/backups/` | Metadata backups |

## tag_mappings.json

`tag_mappings.json` is created on first run in `base_path` with default display tag mappings. It maps `ai_signals` field values to human-readable display tags shown in the library and detail pages.

Edit this file and restart the service to change display tag labels without any code changes.

Default mappings include: Gay, Lesbian, Straight, Trans-inclusive, Solo, Group, POV, Outdoor, Public.

## NudeNet threshold

The NudeNet confidence threshold controls how certain the classifier must be before writing an AI signal. The default is `0.5`. Detections below the threshold are stored as `null` rather than committed as low-confidence labels.

Change this value in Administration → Tag Management → Scoring without editing any files.

## Tag prompts

Prompt edits made in AI Tag Studio are stored in `settings.json` under `tag_prompts` (tag → list of phrases), on top of the shipped defaults in `app.py`. Removing a tag's entry restores its defaults.

## Learning

AI Tag Studio's learning settings are stored in `settings.json` under `learning`:

- `bulk_weight`: how much a batch decision counts against a one-by-one decision. The default is `0.6` and the allowed range is `0.5`–`0.67`; a value outside it is reset to the default at startup.
- `model_version` and `trained_at`: written by **Retrain now**. If they are missing or older than the stored models, TeleSaved takes them from the models at startup.

The learned models themselves live in the database (see below), so metadata backups include them.

## Database schema

`SQLITE_SCHEMA_VERSION = 3`. Schema migrations run automatically at startup:

- `ai_signals` TEXT column on `videos` table
- `audio_language` TEXT indexed column on `videos` table
- `video_tag_labels (path, tag, label_source, created_at)` table
- `video_raw_scores (path, entry_json, updated_at)` table (4.6.0): each newly processed video's raw per-tag scores, feedback bias and learned part, so weight changes re-apply instantly
- `learned_tag_models (tag, version, model_json, trained_at)` table (4.6.0): the per-tag learned models from the last retrain

## Environment overrides

Useful systemd overrides include:

```ini
Environment=TELESAVED_WHISPER_BIN=/opt/telesaved/venv/bin/whisper
Environment=TELESAVED_WHISPER_DEVICE=cpu
Environment=TELESAVED_WHISPER_MODEL=tiny
Environment=TELESAVED_WHISPER_TIMEOUT=3600
Environment=CUDA_VISIBLE_DEVICES=
```

Keep `config.json`, session files, databases, logs, media, and runtime state out of Git.
