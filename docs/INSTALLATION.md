# Installation

TeleSaved AI is designed for a Debian/Ubuntu-style host and installs cleanly under `/opt/telesaved`.

## System requirements

| Component | Minimum | Recommended |
|-----------|---------|-------------|
| OS | Debian 11 / Ubuntu 22.04 (x86\_64) | Debian 12 / Ubuntu 24.04 |
| Python | 3.10 | 3.11+ |
| RAM | 4 GB | 8 GB+ |
| CPU | 2 cores | 4+ cores |
| Disk | 20 GB free (OS + app + models) | 100 GB+ (media vault separate) |
| FFmpeg | 4.x | 6.x |
| GPU | Not required | CUDA GPU speeds up CLIP, NudeNet, and Whisper significantly |

**AI model disk footprint (downloaded once on first use, cached in `$XDG_CACHE_HOME`):**

| Model | Size |
|-------|------|
| CLIP ViT-B/32 | ~350 MB |
| YOLOv8n | ~6 MB |
| NudeNet | ~90 MB |
| Whisper `base` (default) | ~145 MB |
| Whisper `small` | ~465 MB |
| Whisper `medium` | ~1.5 GB |
| Whisper `large-v2` | ~2.9 GB |

Ensure at least 5 GB free disk space beyond your vault before installing to accommodate model caches.

## Install from Debian package (recommended)

Build the package from the repository root:

```bash
chmod +x build-telesaved-deb.sh
./build-telesaved-deb.sh
sudo apt install ./dist/telesaved-ai_4.5.5_all.deb
```

The package:
- Creates a dedicated non-root `telesaved` system user.
- Installs files under `/opt/telesaved`.
- Creates and populates the Python venv on first install.
- Registers and enables a systemd service.

After installation, open `http://SERVER_IP:8080/` and complete the setup wizard.

By default TeleSaved answers on every address of the server. To limit that, set [`bind_host`](CONFIGURATION.md#bind_host).

## Install from source

### Required system packages

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip python3-dev build-essential git ffmpeg curl
```

### Copy application files

```bash
sudo mkdir -p /opt/telesaved
sudo cp -a app.py frontend build-telesaved-deb.sh config.example.json requirements.txt systemd scripts install-ldap-deps.sh /opt/telesaved/
cd /opt/telesaved
```

### Create the Python virtual environment

```bash
sudo ./scripts/install-telesaved-venv.sh
```

The installer creates `/opt/telesaved/venv`, installs CPU PyTorch, installs TeleSaved dependencies, installs CLIP, installs the systemd unit, and starts the service.

### Service management

```bash
sudo systemctl daemon-reload
sudo systemctl enable telesaved
sudo systemctl restart telesaved
sudo systemctl status telesaved --no-pager
```

Open `http://SERVER_IP:8080/` and complete the 4-step setup wizard to configure Telegram credentials, vault path, and the initial Admin account.

By default TeleSaved answers on every address of the server. To limit that, set [`bind_host`](CONFIGURATION.md#bind_host).

## First run

On first launch with no `config.json`, TeleSaved automatically shows the setup wizard:

1. **Welcome** — legal disclaimer acknowledgement.
2. **Credentials** — Telegram API ID, API hash, and phone number. Validated live against Telegram before advancing.
3. **Vault path** — where downloaded media and metadata are stored.
4. **Admin account** — username and password for the initial Admin user, and the setup code. The code proves the server is yours. To see it, run this on the server:

   ```bash
   sudo journalctl -u telesaved | grep "Setup code:" | tail -1
   ```

   It changes each time TeleSaved restarts. The log file in the data folder, `telesaved.log`, shows it too. If an earlier attempt already created the account, sign in with it here.

The settings take effect after a restart. The wizard's last page shows the command: `sudo telesaved-telegram-login` connects your Telegram account and restarts TeleSaved, and `sudo systemctl restart telesaved` only restarts it. The page then continues by itself.

If the vault path already holds a TeleSaved library with accounts, those accounts are kept, and you sign in with one of them.

After the restart, add a Telegram source under Administration → Sources.

### Air-gapped or offline installation

Step 2 makes a live outbound connection to Telegram to validate your credentials. On isolated networks this will time out and block the wizard.

To bypass the live validation:

1. Enter your Telegram **API ID** and **API hash** (phone number is optional for skip mode).
2. Click **"Skip validation (offline / air-gapped) →"** — the small link below the main button.
3. Complete the vault path and admin account steps normally.

> **Note:** Skipping validation does not disable Telegram sync — it only skips the connectivity check during setup. TeleSaved will attempt to connect to Telegram on first sync. If the credentials are wrong, sync jobs will fail with an `API_ID_INVALID` or `AUTH_KEY` error in the Logs panel.

## Upgrade notes

- Back up `/opt/telesaved/config.json`.
- Back up the configured `base_path` metadata files (database, auth, jobs).
- Apply the new files or install the new package.
- Restart `telesaved.service`.
- Schema migrations run automatically on startup — no manual DB changes required.
