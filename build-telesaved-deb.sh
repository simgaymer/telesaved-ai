#!/usr/bin/env bash
# Build a portable TeleSaved AI Debian package.
#
# Key design choice:
#   The package does NOT copy the builder machine's Python virtual environment.
#   During package installation, the target Debian/Ubuntu machine creates its
#   own /opt/telesaved/venv with its own Python 3.13 or 3.14 interpreter.
#
# The package version is read from APP_VERSION in app.py, so bumping the app version needs no
# builder edit. Set DEB_REVISION (e.g. "-2") to rebuild the same app version as a new revision.
#
# Default source: /opt/telesaved
# Default output: /opt/telesaved/dist/telesaved-ai_<APP_VERSION>_all.deb
#
# Usage:
#   sudo bash build-telesaved-deb.sh
#
# Optional overrides:
#   SOURCE_DIR=/path/to/telesaved OUTPUT_DIR=/path/to/output DEB_REVISION=-2 \
#     sudo -E bash build-telesaved-deb.sh
#
# Keeping this file current: tests/test_deb_builder.py fails when app code imports a package the
# runtime requirements below don't install, when app.py loads a repo file not in PACKAGED_PATHS,
# or when the CLIP pin drifts from requirements.txt. CI also builds the .deb on every pull request.

set -Eeuo pipefail
IFS=$'\n\t'
umask 022

PACKAGE_NAME="telesaved-ai"
SOURCE_DIR="${SOURCE_DIR:-/opt/telesaved}"
OUTPUT_DIR="${OUTPUT_DIR:-${SOURCE_DIR}/dist}"
DEB_REVISION="${DEB_REVISION:-}"
APP_VERSION=""        # read from app.py by read_app_version
PACKAGE_VERSION=""
BUILD_ROOT=""
LOG_FILE=""
PACKAGE_FILE=""

# What goes into /opt/telesaved. This is an allowlist on purpose: SOURCE_DIR is usually the live
# /opt/telesaved, which also holds config.json, the Telegram session, databases, the service's HOME
# (.cache with downloaded model weights) and possibly media. A denylist ships anything new by
# default; an allowlist can't. Add a path here when app code starts loading a new repo file.
PACKAGED_PATHS=(
    app.py
    telesaved
    frontend
    config.example.json
    requirements.txt
    scripts
    docs
    man
    README.md
    CHANGELOG.md
    ARCHITECTURE.md
    SECURITY.md
    LICENSE
    NOTICE
)
# frontend/static/app.js is built by "npm run build" and committed, so packaging needs no Node.js.
REQUIRED_PATHS=(app.py telesaved/__init__.py frontend/index.html frontend/static/app.js frontend/static/app.css man/telesaved.8)
# Every command installed in /usr/local/sbin, plus the service itself, ships a man page from man/.
MAN_PAGES=(telesaved telesaved-telegram-login telesaved-repair-dependencies telesaved-migrate)

BLUE='\033[1;34m'
GREEN='\033[1;32m'
YELLOW='\033[1;33m'
RED='\033[1;31m'
RESET='\033[0m'

info() { printf '\n%b==> %s%b\n' "$BLUE" "$*" "$RESET"; }
ok()   { printf '%b[OK]%b %s\n' "$GREEN" "$RESET" "$*"; }
warn() { printf '%b[WARN]%b %s\n' "$YELLOW" "$RESET" "$*" >&2; }
die()  { printf '%b[FAIL]%b %s\n' "$RED" "$RESET" "$*" >&2; exit 1; }

python_syntax_check() {
    local file_path="$1"
    python3 - "$file_path" <<'PY_CHECK'
from pathlib import Path
import sys
path = Path(sys.argv[1])
source = path.read_text(encoding="utf-8")
compile(source, str(path), "exec")
PY_CHECK
}

cleanup() {
    if [[ -n "$BUILD_ROOT" && -d "$BUILD_ROOT" ]]; then
        rm -rf "$BUILD_ROOT"
    fi
}

on_error() {
    local exit_code=$?
    printf '\n%b[FAIL]%b Build failed at line %s with exit code %s.\n' \
        "$RED" "$RESET" "$1" "$exit_code" >&2
    printf 'Build log: %s\n' "$LOG_FILE" >&2
    exit "$exit_code"
}

trap cleanup EXIT
trap 'on_error "$LINENO"' ERR

require_root() {
    [[ ${EUID:-$(id -u)} -eq 0 ]] || die "Run this builder as root: sudo bash $0"
}

require_source_tree() {
    local rel
    [[ -d "$SOURCE_DIR" ]] || die "Source directory does not exist: $SOURCE_DIR"
    for rel in "${REQUIRED_PATHS[@]}"; do
        [[ -f "$SOURCE_DIR/$rel" ]] || die "Missing required source file: $SOURCE_DIR/$rel"
    done

    python_syntax_check "$SOURCE_DIR/app.py" || \
        die "The source app.py does not pass Python syntax compilation."
}

read_app_version() {
    APP_VERSION="$(python3 - "$SOURCE_DIR/app.py" <<'PY_VERSION'
import ast
import sys

tree = ast.parse(open(sys.argv[1], encoding="utf-8").read(), filename=sys.argv[1])
for node in tree.body:
    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "APP_VERSION" for t in node.targets):
        if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            print(node.value.value)
            break
else:
    raise SystemExit("No top-level APP_VERSION = \"x.y.z\" string assignment found in app.py.")
PY_VERSION
)"
    [[ "$APP_VERSION" =~ ^[0-9]+(\.[0-9]+)*$ ]] || \
        die "APP_VERSION in app.py is not a plain dotted version: '$APP_VERSION'"
    [[ -z "$DEB_REVISION" || "$DEB_REVISION" =~ ^-[0-9A-Za-z.+~]+$ ]] || \
        die "DEB_REVISION must look like -2 (got '$DEB_REVISION')"

    PACKAGE_VERSION="${APP_VERSION}${DEB_REVISION}"
    LOG_FILE="${OUTPUT_DIR}/build-telesaved-${PACKAGE_VERSION}.log"
    PACKAGE_FILE="${OUTPUT_DIR}/${PACKAGE_NAME}_${PACKAGE_VERSION}_all.deb"
}

ensure_build_tools() {
    local missing=()
    local command_name

    for command_name in python3 rsync dpkg-deb dpkg-parsechangelog gzip; do
        command -v "$command_name" >/dev/null 2>&1 || missing+=("$command_name")
    done

    if (( ${#missing[@]} > 0 )); then
        info "Installing package-build prerequisites"
        apt-get update
        DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
            python3 rsync dpkg-dev gzip ca-certificates
    fi

    for command_name in python3 rsync dpkg-deb gzip; do
        command -v "$command_name" >/dev/null 2>&1 || \
            die "Required build command is unavailable: $command_name"
    done
}

prepare_output() {
    install -d -m 0755 "$OUTPUT_DIR"
    touch "$LOG_FILE"
    chmod 0644 "$LOG_FILE"
    exec > >(tee -a "$LOG_FILE") 2>&1

    info "Building ${PACKAGE_NAME} ${PACKAGE_VERSION}"
    printf 'Source application: %s\n' "$SOURCE_DIR"
    printf 'Output package:     %s\n' "$PACKAGE_FILE"
    printf 'Package strategy:  target-created Python venv (3.13 or 3.14)\n'
}

create_package_tree() {
    BUILD_ROOT="$(mktemp -d -t telesaved-deb.XXXXXXXX)"
    local package_root="$BUILD_ROOT/pkg"

    install -d -m 0755 \
        "$package_root/DEBIAN" \
        "$package_root/opt/telesaved" \
        "$package_root/lib/systemd/system" \
        "$package_root/usr/local/sbin" \
        "$package_root/usr/lib/telesaved" \
        "$package_root/usr/share/doc/${PACKAGE_NAME}" \
        "$package_root/usr/share/man/man8"
}

copy_application() {
    local package_root="$BUILD_ROOT/pkg"

    info "Copying TeleSaved application files"

    local rel
    for rel in "${PACKAGED_PATHS[@]}"; do
        if [[ -e "$SOURCE_DIR/$rel" ]]; then
            rsync -a \
                --exclude '__pycache__/' \
                --exclude '*.pyc' \
                --exclude '*.pyo' \
                "$SOURCE_DIR/$rel" "$package_root/opt/telesaved/"
        else
            warn "Optional source path not found, not packaged: $rel"
        fi
    done

    for rel in "${REQUIRED_PATHS[@]}"; do
        [[ -f "$package_root/opt/telesaved/$rel" ]] || \
            die "$rel was not copied into the package tree."
    done
}

validate_application() {
    local app_root="$BUILD_ROOT/pkg/opt/telesaved"
    local module

    info "Validating the application sources"

    for module in "$app_root/app.py" "$app_root"/telesaved/*.py; do
        python_syntax_check "$module" || die "Python syntax check failed: $module"
    done

    # The app is packaged unmodified. Older builders rewrote APP_VERSION and start_client() in the
    # packaged app.py; both now live in app.py itself, so they are only checked here.
    grep -q "^APP_VERSION = \"${APP_VERSION}\"" "$app_root/app.py" || \
        die "Packaged app.py does not declare APP_VERSION = \"${APP_VERSION}\"."
    # start_client() must keep the web UI running when the Telegram session is not authorized yet,
    # and point the admin at this package's telesaved-telegram-login helper.
    grep -q "telesaved-telegram-login" "$app_root/app.py" || \
        die "app.py no longer mentions telesaved-telegram-login: start_client() and the packaged Telegram helper are out of sync."

    ok "Application sources passed syntax and packaging checks."
}

write_runtime_requirements() {
    local package_root="$BUILD_ROOT/pkg"

    # Versions are intentionally pinned to the dependency set proven on the
    # Debian 13 / Python 3.13 TeleSaved repair, with NumPy corrected to 2.4.6
    # so it remains compatible with Numba 0.66.0 and Whisper.
    # Every package in requirements.txt must appear here too (tests/test_deb_builder.py checks);
    # torch/torchvision and CLIP are installed separately by install-runtime.sh.
    cat > "$package_root/usr/lib/telesaved/requirements-runtime.txt" <<'REQUIREMENTS'
aiohttp==3.14.1
Telethon==1.44.0
ldap3==2.9.1
PyJWT[crypto]>=2.8,<3
Pillow==12.3.0
numpy==2.4.6
numba==0.66.0
faiss-cpu==1.14.3
ultralytics==8.4.100
openai-whisper==20250625
nudenet>=3.4,<4
requests>=2.31,<3
tiktoken>=0.11,<1
ftfy>=6.3,<7
regex>=2024.11.6
tqdm>=4.67,<5
REQUIREMENTS
}

write_runtime_installer() {
    local package_root="$BUILD_ROOT/pkg"

    cat > "$package_root/usr/lib/telesaved/install-runtime.sh" <<'RUNTIME_INSTALLER'
#!/usr/bin/env bash
set -Eeuo pipefail
IFS=$'\n\t'
umask 022

APP_DIR="/opt/telesaved"
VENV_DIR="$APP_DIR/venv"
BACKUP_VENV="$APP_DIR/venv.pre-package-install"
REQUIREMENTS="/usr/lib/telesaved/requirements-runtime.txt"
PYTHON_BIN="${TELESAVED_PYTHON_BIN:-/usr/bin/python3}"
TORCH_INDEX_URL="https://download.pytorch.org/whl/cpu"
LOG_FILE="/var/log/telesaved-runtime-install.log"

exec > >(tee -a "$LOG_FILE") 2>&1

info() { printf '\n==> %s\n' "$*"; }
fail() { printf '\n[FAIL] %s\n' "$*" >&2; exit 1; }

restore_previous_venv() {
    local exit_code=$?
    if [[ $exit_code -ne 0 ]]; then
        printf '\n[FAIL] Runtime installation failed with exit code %s.\n' "$exit_code" >&2
        rm -rf "$VENV_DIR"
        if [[ -d "$BACKUP_VENV" ]]; then
            mv "$BACKUP_VENV" "$VENV_DIR"
            printf '[RECOVERY] Restored the previous TeleSaved venv.\n' >&2
        fi
    fi
    exit "$exit_code"
}
trap restore_previous_venv EXIT

[[ -x "$PYTHON_BIN" ]] || fail "Python interpreter not found: $PYTHON_BIN"
[[ -f "$APP_DIR/app.py" ]] || fail "TeleSaved app.py is missing."
[[ -f "$REQUIREMENTS" ]] || fail "Runtime requirements file is missing."

PYTHON_VERSION="$($PYTHON_BIN -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
case "$PYTHON_VERSION" in
    3.13|3.14)
        ;;
    *)
        fail "TeleSaved supports target Python 3.13 or 3.14; found $PYTHON_VERSION."
        ;;
esac

PYTHON="$VENV_DIR/bin/python"
PIP=("$PYTHON" -m pip)

# Validate a venv. Every step ends in `|| return 1` because errexit is off inside an `if`.
validate_runtime() {
    info "Validating Python dependency consistency"
    "${PIP[@]}" check || return 1

    info "Validating TeleSaved imports"
    "$PYTHON" - <<'PY' || return 1
import sys
import aiohttp
import telethon
import ldap3
import jwt
import torch
import torchvision
import clip
import PIL
import ultralytics
import numpy
import numba
import faiss
import whisper

print("Python:", sys.version.replace("\n", " "))
print("aiohttp:", aiohttp.__version__)
print("Telethon:", telethon.__version__)
print("ldap3:", ldap3.__version__)
print("PyJWT:", jwt.__version__)
print("torch:", torch.__version__)
print("torchvision:", torchvision.__version__)
print("clip:", clip.__file__)
print("Pillow:", PIL.__version__)
print("Ultralytics:", ultralytics.__version__)
print("NumPy:", numpy.__version__)
print("Numba:", numba.__version__)
print("FAISS:", getattr(faiss, "__version__", "version not exposed"))
print("Whisper:", whisper.__file__)
assert torch.cuda.is_available() is False, "CPU package unexpectedly reports CUDA available"
PY

    info "Checking the optional NudeNet detector"
    # The app runs without NudeNet (adult-content classification is then off), so this only warns.
    if "$PYTHON" -c 'import nudenet' >/dev/null 2>&1; then
        printf 'NudeNet: available\n'
    else
        printf '[WARN] NudeNet did not import; adult-content classification will be disabled.\n' >&2
    fi

    info "Validating application syntax and Whisper CLI"
    "$PYTHON" -m py_compile "$APP_DIR/app.py" "$APP_DIR"/telesaved/*.py || return 1
    "$VENV_DIR/bin/whisper" --help >/dev/null || return 1
}

# Everything that decides what goes into the venv: this script (pip/torch/CLIP pins), the runtime
# requirements, the Python minor version and the CPU architecture. Same fingerprint and a venv that
# still validates means an upgrade can keep it instead of downloading and reinstalling every wheel.
STAMP_FILE="$VENV_DIR/.telesaved-runtime.sha256"
RUNTIME_FINGERPRINT="$(
    { cat "${BASH_SOURCE[0]}" "$REQUIREMENTS"; printf 'python=%s\narch=%s\n' "$PYTHON_VERSION" "$(uname -m)"; } \
        | sha256sum | cut -d' ' -f1
)"

if [[ "${TELESAVED_FORCE_RUNTIME_REINSTALL:-0}" != "1" && -x "$PYTHON" && -f "$STAMP_FILE" \
      && "$(cat "$STAMP_FILE")" == "$RUNTIME_FINGERPRINT" ]]; then
    info "Python dependencies are unchanged since the last install; checking the existing venv"
    if validate_runtime; then
        trap - EXIT
        printf '\n[OK] Reused the existing TeleSaved runtime at %s (no packages downloaded).\n' "$VENV_DIR"
        exit 0
    fi
    printf '[WARN] The existing venv failed validation; rebuilding it.\n' >&2
fi

info "Preparing TeleSaved Python $PYTHON_VERSION virtual environment"
rm -rf "$BACKUP_VENV"
if [[ -d "$VENV_DIR" ]]; then
    mv "$VENV_DIR" "$BACKUP_VENV"
fi

"$PYTHON_BIN" -m venv "$VENV_DIR"

info "Installing compatible Python packaging tools"
# PyTorch 2.13 requires setuptools >=77.0.3. OpenAI CLIP's legacy setup.py
# still requires pkg_resources, so setuptools must remain below 81.
"${PIP[@]}" install --upgrade \
    "pip==26.1.2" \
    "setuptools==80.9.0" \
    "wheel==0.47.0" \
    "packaging==26.2"

info "Installing CPU-only PyTorch and torchvision"
"${PIP[@]}" install --upgrade \
    --index-url "$TORCH_INDEX_URL" \
    "torch==2.13.0+cpu" \
    "torchvision==0.28.0+cpu"

info "Installing OpenAI CLIP"
"${PIP[@]}" install --no-build-isolation \
    "git+https://github.com/openai/CLIP.git@d50d76daa670286dd6cacf3bcd80b5e4823fc8e1"

info "Installing TeleSaved runtime dependencies"
"${PIP[@]}" install --upgrade -r "$REQUIREMENTS"

validate_runtime || fail "The new TeleSaved runtime failed validation."

printf '%s\n' "$RUNTIME_FINGERPRINT" > "$STAMP_FILE"
rm -rf "$BACKUP_VENV"
trap - EXIT
printf '\n[OK] TeleSaved runtime environment is ready at %s\n' "$VENV_DIR"
RUNTIME_INSTALLER

    chmod 0755 "$package_root/usr/lib/telesaved/install-runtime.sh"
}

write_service() {
    local package_root="$BUILD_ROOT/pkg"

    cat > "$package_root/lib/systemd/system/telesaved.service" <<'SERVICE'
[Unit]
Description=TeleSaved AI local media archive
Wants=network-online.target
After=network-online.target local-fs.target

[Service]
Type=simple
User=telesaved
Group=telesaved
WorkingDirectory=/opt/telesaved
Environment=PYTHONUNBUFFERED=1
Environment=PYTHONDONTWRITEBYTECODE=1
Environment=CUDA_VISIBLE_DEVICES=
Environment=PATH=/opt/telesaved/venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
Environment=TELESAVED_WHISPER_BIN=/opt/telesaved/venv/bin/whisper
Environment=HOME=/opt/telesaved
Environment=XDG_CACHE_HOME=/opt/telesaved/.cache
ExecStart=/opt/telesaved/venv/bin/python /opt/telesaved/app.py
Restart=on-failure
RestartSec=10
TimeoutStartSec=0
KillSignal=SIGINT

[Install]
WantedBy=multi-user.target
SERVICE
}

write_helper_commands() {
    local package_root="$BUILD_ROOT/pkg"

    cat > "$package_root/usr/local/sbin/telesaved-telegram-login" <<'LOGIN_HELPER'
#!/usr/bin/env bash
set -Eeuo pipefail
IFS=$'\n\t'

APP_DIR="/opt/telesaved"
PYTHON="$APP_DIR/venv/bin/python"
CONFIG="$APP_DIR/config.json"
SERVICE="telesaved.service"

[[ ${EUID:-$(id -u)} -eq 0 ]] || {
    printf 'Run this command as root: sudo telesaved-telegram-login\n' >&2
    exit 1
}
[[ -x "$PYTHON" ]] || {
    printf 'TeleSaved virtual environment is missing. Run: sudo telesaved-repair-dependencies\n' >&2
    exit 1
}
[[ -f "$CONFIG" ]] || {
    printf 'Telegram credentials are not configured yet. Complete the TeleSaved setup page first.\n' >&2
    exit 2
}

systemctl stop "$SERVICE" >/dev/null 2>&1 || true
restart_service() {
    # This runs as root, but the service must be able to write to its Telegram session.
    chown telesaved:telesaved "$APP_DIR"/telesaved_session* 2>/dev/null || true
    systemctl start "$SERVICE" >/dev/null 2>&1 || true
}
trap restart_service EXIT

cd "$APP_DIR"
"$PYTHON" - <<'PY'
import asyncio
import json
from pathlib import Path
from telethon import TelegramClient

app_dir = Path("/opt/telesaved")
config_path = app_dir / "config.json"
session_path = app_dir / "telesaved_session"

try:
    config = json.loads(config_path.read_text(encoding="utf-8"))
except Exception as exc:
    raise SystemExit(f"Cannot read {config_path}: {exc}")

try:
    api_id = int(config.get("api_id") or 0)
except Exception as exc:
    raise SystemExit(f"api_id is invalid: {exc}")
api_hash = str(config.get("api_hash") or "").strip()

if not api_id or not api_hash:
    raise SystemExit("config.json does not contain a valid api_id and api_hash.")

async def authorize():
    print("TeleSaved Telegram authorization")
    print("Telegram may ask for your phone number, login code, and two-step-verification password.")

    client = TelegramClient(str(session_path), api_id, api_hash)
    try:
        await client.start()
        if not await client.is_user_authorized():
            raise SystemExit("Telegram authorization did not complete.")
        me = await client.get_me()
        name = " ".join(
            part
            for part in [getattr(me, "first_name", ""), getattr(me, "last_name", "")]
            if part
        ).strip()
        username = getattr(me, "username", None)
        identity = name or (
            f"@{username}" if username else str(getattr(me, "id", "authorized user"))
        )
        print(f"Telegram authorization completed for: {identity}")
    finally:
        await client.disconnect()

asyncio.run(authorize())
PY

printf '\nTelegram is authorized. TeleSaved is being restarted.\n'
LOGIN_HELPER

    cat > "$package_root/usr/local/sbin/telesaved-repair-dependencies" <<'REPAIR_HELPER'
#!/usr/bin/env bash
set -Eeuo pipefail

[[ ${EUID:-$(id -u)} -eq 0 ]] || {
    printf 'Run this command as root: sudo telesaved-repair-dependencies\n' >&2
    exit 1
}

systemctl stop telesaved.service >/dev/null 2>&1 || true
restart_service() {
    systemctl daemon-reload >/dev/null 2>&1 || true
    systemctl start telesaved.service >/dev/null 2>&1 || true
}
trap restart_service EXIT

# A repair always rebuilds: the venv may pass the fingerprint check and still be broken.
TELESAVED_FORCE_RUNTIME_REINSTALL=1 /usr/lib/telesaved/install-runtime.sh
printf '\nTeleSaved dependencies were rebuilt successfully.\n'
REPAIR_HELPER

    cat > "$package_root/usr/local/sbin/telesaved-migrate" <<'MIGRATE_HELPER'
#!/usr/bin/env bash
# Move a TeleSaved library, with its files and data, to a new server or merge it into a running one.
#   sudo telesaved-migrate check [--out FOLDER]
#   sudo telesaved-migrate export FOLDER [--include-telegram-session]   (on the old server)
#   sudo telesaved-migrate verify FOLDER            (on the new server, after copying FOLDER)
#   sudo telesaved-migrate import FOLDER [--merge] [--telegram keep|incoming]
#                                 [--map-user OLD=NEW ...] [--skip-users] [--move]
# export and import stop the service while they run and start it again afterwards.
set -Eeuo pipefail

APP_DIR="/opt/telesaved"
PYTHON="$APP_DIR/venv/bin/python"
SERVICE="telesaved.service"

[[ ${EUID:-$(id -u)} -eq 0 ]] || {
    printf 'Run this command as root: sudo telesaved-migrate %s\n' "$*" >&2
    exit 1
}
[[ -x "$PYTHON" ]] || {
    printf 'TeleSaved virtual environment is missing. Run: sudo telesaved-repair-dependencies\n' >&2
    exit 1
}

case "${1:-}" in
    export|import)
        systemctl stop "$SERVICE" >/dev/null 2>&1 || true
        restart_service() {
            systemctl start "$SERVICE" >/dev/null 2>&1 || true
        }
        trap restart_service EXIT
        ;;
esac

cd "$APP_DIR"
"$PYTHON" -m telesaved.migration --app-dir "$APP_DIR" "$@"
MIGRATE_HELPER

    chmod 0755 \
        "$package_root/usr/local/sbin/telesaved-telegram-login" \
        "$package_root/usr/local/sbin/telesaved-repair-dependencies" \
        "$package_root/usr/local/sbin/telesaved-migrate"
}

write_man_pages() {
    local package_root="$BUILD_ROOT/pkg"
    local man_dir="$package_root/usr/share/man/man8"
    local man_date name source target

    info "Installing man pages"
    # SOURCE_DATE_EPOCH keeps rebuilds of the same tree byte-identical.
    man_date="$(date -u -d "@${SOURCE_DATE_EPOCH:-$(date +%s)}" +%Y-%m-%d)"
    for name in "${MAN_PAGES[@]}"; do
        source="$SOURCE_DIR/man/${name}.8"
        [[ -f "$source" ]] || die "Missing man page: man/${name}.8"
        target="$man_dir/${name}.8"
        sed -e "s/@APP_VERSION@/${APP_VERSION}/g" -e "s/@DATE@/${man_date}/g" "$source" > "$target"
        ! grep -q '@[A-Z_]*@' "$target" || die "man/${name}.8 has an unreplaced @PLACEHOLDER@."
        if command -v groff >/dev/null 2>&1; then
            local warnings
            warnings="$(LC_ALL=C.UTF-8 groff -man -Tutf8 -ww -z "$target" 2>&1)" || true
            [[ -z "$warnings" ]] || die "man/${name}.8 has formatting problems: $warnings"
        fi
        gzip -9n "$target"
    done
    ok "Installed ${#MAN_PAGES[@]} man pages."
}

write_maintainer_scripts() {
    local package_root="$BUILD_ROOT/pkg"

    cat > "$package_root/DEBIAN/postinst" <<'POSTINST_BODY'
#!/usr/bin/env bash
set -Eeuo pipefail

case "${1:-configure}" in
    configure|abort-upgrade|abort-remove|abort-deconfigure)
        ;;
    *)
        exit 0
        ;;
esac

# Create dedicated service user if it does not already exist (idempotent).
if ! id -u telesaved >/dev/null 2>&1; then
    useradd --system --no-create-home --shell /usr/sbin/nologin telesaved
fi

# GPU access for browser playback copies (VA-API / Quick Sync encode through /dev/dri/renderD*).
# Without it TeleSaved falls back to CPU encoding, so a missing group is not an error.
for gpu_group in render video; do
    if getent group "$gpu_group" >/dev/null 2>&1; then
        usermod -aG "$gpu_group" telesaved || true
    fi
done

install -d -m 0755 /opt/telesaved
install -d -m 0755 /opt/telesaved/.cache
chown -R telesaved:telesaved /opt/telesaved
systemctl stop telesaved.service >/dev/null 2>&1 || true

recover_service() {
    systemctl daemon-reload >/dev/null 2>&1 || true
    systemctl start telesaved.service >/dev/null 2>&1 || true
}
trap recover_service ERR

# Point pip, PyTorch, and other XDG-aware tools at /opt/telesaved so they
# don't try to write to /home/telesaved which does not exist (--no-create-home).
export HOME=/opt/telesaved
export XDG_CACHE_HOME=/opt/telesaved/.cache

/usr/lib/telesaved/install-runtime.sh

systemctl daemon-reload
systemctl enable telesaved.service >/dev/null
systemctl restart telesaved.service
trap - ERR

POSTINST_BODY
    # Append version banner — interpolated in builder shell so PACKAGE_VERSION expands.
    echo "printf '\\nTeleSaved AI ${PACKAGE_VERSION} installed.\\n'" >> "$package_root/DEBIAN/postinst"
    cat >> "$package_root/DEBIAN/postinst" <<'POSTINST_TAIL'
printf 'Web interface: http://SERVER-IP:8080\n'
printf 'Setup code for a new server: sudo journalctl -u telesaved | grep "Setup code:" | tail -1\n'
printf 'It answers on all addresses unless bind_host in /opt/telesaved/config.json limits them: man telesaved\n'
printf 'Telegram login: sudo telesaved-telegram-login\n'
printf 'Dependency repair: sudo telesaved-repair-dependencies\n'
printf 'Move to a new server: sudo telesaved-migrate check\n'
POSTINST_TAIL

    cat > "$package_root/DEBIAN/prerm" <<'PRERM'
#!/usr/bin/env bash
set -e

case "${1:-remove}" in
    upgrade)
        systemctl stop telesaved.service >/dev/null 2>&1 || true
        ;;
    remove|deconfigure)
        systemctl disable --now telesaved.service >/dev/null 2>&1 || true
        ;;
esac

exit 0
PRERM

    cat > "$package_root/DEBIAN/postrm" <<'POSTRM'
#!/usr/bin/env bash
set -e

systemctl daemon-reload >/dev/null 2>&1 || true

if [[ "${1:-}" == "purge" ]]; then
    rm -rf /opt/telesaved/venv /opt/telesaved/venv.pre-package-install
fi

exit 0
POSTRM

    chmod 0755 \
        "$package_root/DEBIAN/postinst" \
        "$package_root/DEBIAN/prerm" \
        "$package_root/DEBIAN/postrm"
}

write_control_metadata() {
    local package_root="$BUILD_ROOT/pkg"
    local installed_size

    installed_size="$(du -sk "$package_root" | awk '{print $1}')"

    cat > "$package_root/DEBIAN/control" <<CONTROL
Package: ${PACKAGE_NAME}
Version: ${PACKAGE_VERSION}
Section: utils
Priority: optional
Architecture: all
Maintainer: Jamie Villegas <jamie@simgaymer.com>
Depends: python3 (>= 3.13), python3-venv, python3-pip, ffmpeg, git, ca-certificates, libgl1, libgomp1, libglib2.0-0 | libglib2.0-0t64
Suggests: intel-media-va-driver | mesa-va-drivers, vainfo
Installed-Size: ${installed_size}
Homepage: https://github.com/simgaymer/telesaved-ai
Description: Local-first Telegram media archive with AI indexing
 TeleSaved AI downloads and organizes configured Telegram video sources,
 generates previews, performs CLIP and YOLO analysis, provides semantic
 FAISS search, supports Whisper transcription, and exposes a local web UI.
 .
 This package creates its Python virtual environment on the target machine,
 preventing Python 3.13/3.14 and cross-distribution venv incompatibilities.
CONTROL

    local build_date
    build_date="$(date -R)"
    cat > "$package_root/usr/share/doc/${PACKAGE_NAME}/changelog.Debian" <<CHANGELOG
telesaved-ai (${PACKAGE_VERSION}) unstable; urgency=medium

  * TeleSaved AI ${APP_VERSION}. Application changes are listed in
    /opt/telesaved/CHANGELOG.md.
  * Build the Python virtual environment on the target system
    (Python 3.13 or 3.14), with CPU-only PyTorch 2.13 and torchvision 0.28.
  * Install OpenAI CLIP, Whisper, FAISS, Ultralytics, NudeNet, Telethon,
    aiohttp, LDAP and PyJWT (OIDC).
  * Keep the web interface running when Telegram credentials exist but the
    Telethon session has not yet been authorized.
  * Provide telesaved-telegram-login, telesaved-repair-dependencies and
    telesaved-migrate (move a library and its data to a new server).
  * Pin NumPy below 2.5 for Numba 0.66 / Whisper compatibility, and
    setuptools below 81 for OpenAI CLIP's legacy setup.py.

 -- Jamie Villegas <jamie@simgaymer.com>  ${build_date}
CHANGELOG

    gzip -9n "$package_root/usr/share/doc/${PACKAGE_NAME}/changelog.Debian"

    cat > "$package_root/usr/share/doc/${PACKAGE_NAME}/README.Debian" <<'README'
TeleSaved AI Debian package
===========================

This package deliberately creates /opt/telesaved/venv on the machine where
it is installed. It does not copy a venv from the machine that built the .deb.
This permits a package built on Ubuntu with Python 3.14 to be installed on
Debian 13 / Proxmox with Python 3.13.

The target machine must have internet access during package configuration so
pip can retrieve CPU PyTorch and the other Python runtime dependencies.

Useful commands:

  systemctl status telesaved.service --no-pager
  journalctl -u telesaved.service -n 100 --no-pager
  sudo telesaved-telegram-login
  sudo telesaved-repair-dependencies
  sudo telesaved-migrate check      (then export / verify / import)

Manual pages: man telesaved, man telesaved-telegram-login,
man telesaved-repair-dependencies, man telesaved-migrate.

Application-generated configuration, Telegram session files, databases, and
media metadata are intentionally not included in the package build.
README
}

normalize_permissions() {
    local package_root="$BUILD_ROOT/pkg"

    find "$package_root" -type d -exec chmod 0755 {} +
    find "$package_root" -type f -exec chmod 0644 {} +

    chmod 0755 \
        "$package_root/DEBIAN/postinst" \
        "$package_root/DEBIAN/prerm" \
        "$package_root/DEBIAN/postrm" \
        "$package_root/usr/lib/telesaved/install-runtime.sh" \
        "$package_root/usr/local/sbin/telesaved-telegram-login" \
        "$package_root/usr/local/sbin/telesaved-repair-dependencies" \
        "$package_root/usr/local/sbin/telesaved-migrate"

    # Preserve executable bits on any application scripts from the source tree.
    while IFS= read -r -d '' script; do
        chmod 0755 "$script"
    done < <(find "$package_root/opt/telesaved" -maxdepth 2 -type f -name '*.sh' -print0)
}

validate_package_tree() {
    local package_root="$BUILD_ROOT/pkg"

    info "Validating package contents"

    bash -n "$package_root/DEBIAN/postinst"
    bash -n "$package_root/DEBIAN/prerm"
    bash -n "$package_root/DEBIAN/postrm"
    bash -n "$package_root/usr/lib/telesaved/install-runtime.sh"
    bash -n "$package_root/usr/local/sbin/telesaved-telegram-login"
    bash -n "$package_root/usr/local/sbin/telesaved-repair-dependencies"
    bash -n "$package_root/usr/local/sbin/telesaved-migrate"
    python_syntax_check "$package_root/opt/telesaved/app.py"

    # The interface is whole: the page and every file it loads.
    local rel
    for rel in "${REQUIRED_PATHS[@]}"; do
        [[ -s "$package_root/opt/telesaved/$rel" ]] || die "The package is missing $rel."
    done

    # Every installed command has a man page.
    local command_path
    for command_path in "$package_root"/usr/local/sbin/*; do
        [[ -f "$package_root/usr/share/man/man8/${command_path##*/}.8.gz" ]] || \
            die "${command_path##*/} has no man page: add man/${command_path##*/}.8 and list it in MAN_PAGES."
    done

    # Belt and braces behind the PACKAGED_PATHS allowlist: no live-install data at any depth.
    local leaked
    leaked="$(find "$package_root/opt/telesaved" \
        \( -name 'config.json' -o -name 'telesaved_session*' -o -name '*.db' -o -name '*.db-*' \
           -o -name 'state.json' -o -name 'auth.json' -o -name 'settings.json' -o -name 'feedback.json' \
           -o -name 'jobs.json' -o -name 'faiss_index.bin' -o -name 'faiss_keys.json' \
           -o -name '.cache' -o -name 'venv' -o -name '.venv' -o -name 'playback-copies' \) -print -quit)"
    [[ -z "$leaked" ]] || die "The package contains machine-specific TeleSaved data: ${leaked#"$package_root"}"

    ok "Package tree validation passed."
}

build_package() {
    local package_root="$BUILD_ROOT/pkg"

    info "Building Debian package"
    rm -f "$PACKAGE_FILE"
    dpkg-deb --root-owner-group --build "$package_root" "$PACKAGE_FILE"

    [[ -s "$PACKAGE_FILE" ]] || die "dpkg-deb did not create the package."
}

validate_built_package() {
    info "Inspecting the completed Debian package"

    dpkg-deb --info "$PACKAGE_FILE"

    local contents_file="$BUILD_ROOT/package-contents.txt"
    dpkg-deb --contents "$PACKAGE_FILE" > "$contents_file"

    grep -q './opt/telesaved/app.py' "$contents_file" || die "Built package is missing app.py."
    grep -q './opt/telesaved/frontend/index.html' "$contents_file" || die "Built package is missing the frontend."
    grep -q './opt/telesaved/frontend/static/app.js' "$contents_file" || die "Built package is missing the compiled interface."
    local module
    for module in "$SOURCE_DIR"/telesaved/*.py; do
        grep -qF "./opt/telesaved/telesaved/${module##*/}" "$contents_file" || \
            die "Built package is missing telesaved/${module##*/}."
    done
    grep -q './lib/systemd/system/telesaved.service' "$contents_file" || die "Built package is missing the service unit."
    grep -q './usr/local/sbin/telesaved-telegram-login' "$contents_file" || die "Built package is missing the Telegram helper."
    grep -q './usr/local/sbin/telesaved-migrate' "$contents_file" || die "Built package is missing the migration helper."
    grep -q './usr/lib/telesaved/install-runtime.sh' "$contents_file" || die "Built package is missing the runtime installer."
    local page
    for page in "${MAN_PAGES[@]}"; do
        grep -qF "./usr/share/man/man8/${page}.8.gz" "$contents_file" || die "Built package is missing the ${page}(8) man page."
    done

    ok "Debian package contents validated."
}

print_summary() {
    local size sha
    size="$(du -h "$PACKAGE_FILE" | awk '{print $1}')"
    sha="$(sha256sum "$PACKAGE_FILE" | awk '{print $1}')"

    printf '\n============================================================\n'
    printf 'TeleSaved AI package build complete\n'
    printf 'Package: %s\n' "$PACKAGE_FILE"
    printf 'Size:    %s\n' "$size"
    printf 'SHA256:  %s\n' "$sha"
    printf 'Log:     %s\n' "$LOG_FILE"
    printf '============================================================\n'
    printf '\nInstall on the Debian/Proxmox target with:\n\n'
    printf '  sudo apt install %q\n' "$PACKAGE_FILE"
    printf '\nAfter completing the web setup, authorize Telegram with:\n\n'
    printf '  sudo telesaved-telegram-login\n\n'
}

require_root
ensure_build_tools
require_source_tree
read_app_version
prepare_output
create_package_tree
copy_application
validate_application
write_runtime_requirements
write_runtime_installer
write_service
write_helper_commands
write_man_pages
write_maintainer_scripts
write_control_metadata
normalize_permissions
validate_package_tree
build_package
validate_built_package
print_summary
