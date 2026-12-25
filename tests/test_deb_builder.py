"""Keep build-telesaved-deb.sh in step with the app.

These checks read the builder and the source tree statically, so they run everywhere. Each one
fails with a message saying what to change in the builder. The CI `deb-build` job then builds the
real package on every pull request.
"""

import ast
import os
import re
import shutil
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUILDER = os.path.join(REPO, "build-telesaved-deb.sh")
SOURCE_FILES = [os.path.join(REPO, "app.py")] + sorted(
    os.path.join(REPO, "telesaved", f) for f in os.listdir(os.path.join(REPO, "telesaved")) if f.endswith(".py"))

# Top-level import -> the pip distribution that provides it. A NEW third-party import fails
# test_every_import_is_known until it is added here AND to the builder's runtime requirements.
# None = provided another way (stated in the comment).
IMPORT_TO_DIST = {
    "aiohttp": "aiohttp",
    "telethon": "telethon",
    "ldap3": "ldap3",
    "jwt": "pyjwt",
    "PIL": "pillow",
    "numpy": "numpy",
    "faiss": "faiss-cpu",
    "ultralytics": "ultralytics",
    "nudenet": "nudenet",
    "torch": None,      # install-runtime.sh installs CPU torch from the PyTorch index
    "clip": None,       # install-runtime.sh installs CLIP from git at the pinned commit
    "telesaved": None,  # this repo's package
}
# requirements.txt entries the runtime list doesn't need to repeat.
INSTALLED_SEPARATELY = {"torch", "torchvision", "torchaudio"}


def _builder():
    with open(BUILDER, encoding="utf-8") as f:
        return f.read()


def _heredoc(text, tag):
    m = re.search(rf"<<'{tag}'\n(.*?)\n{tag}\n", text, re.S)
    assert m, f"heredoc {tag} not found in build-telesaved-deb.sh"
    return m.group(1)


def _bash_array(text, name):
    m = re.search(rf"^{name}=\((.*?)\)", text, re.S | re.M)
    assert m, f"{name}=( ... ) not found in build-telesaved-deb.sh"
    return [w for w in re.sub(r"#.*", "", m.group(1)).split() if w]


def _dist_name(requirement):
    name = re.split(r"[\s\[<>=!~;#]", requirement.strip(), maxsplit=1)[0]
    return re.sub(r"[-_.]+", "-", name).lower()


def _requirement_names(lines):
    return {_dist_name(l) for l in lines if l.strip() and not l.lstrip().startswith(("#", "git+", "-"))}


def _runtime_requirements():
    return _requirement_names(_heredoc(_builder(), "REQUIREMENTS").splitlines())


def _third_party_imports():
    found = {}
    for path in SOURCE_FILES:
        tree = ast.parse(open(path, encoding="utf-8").read(), filename=path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                names = [node.module]
            else:
                continue
            for name in names:
                top = name.split(".")[0]
                if top not in sys.stdlib_module_names:
                    found.setdefault(top, os.path.relpath(path, REPO))
    return found


def test_version_comes_from_app_py():
    text = _builder()
    assert not re.search(r'^(PACKAGE|APP)_VERSION="\d', text, re.M), (
        "build-telesaved-deb.sh hard-codes a version; it must read APP_VERSION from app.py (read_app_version)")
    assert "read_app_version" in text


def _app_version():
    tree = ast.parse(open(os.path.join(REPO, "app.py"), encoding="utf-8").read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "APP_VERSION" for t in node.targets):
            return node.value.value
    raise AssertionError("APP_VERSION not found in app.py")


def test_version_strings_match_app_version():
    version = _app_version()
    stale = []
    for rel in ("frontend/src/app.jsx", "frontend/static/app.js"):
        with open(os.path.join(REPO, rel), encoding="utf-8") as f:
            shown = re.findall(r"""(?:brand-ver">|"|What's new in )v(\d+\.\d+\.\d+)""", f.read())
        assert len(shown) == 2, f"expected the sidebar badge and What's new in {rel}, found {shown}"
        stale += [f"{rel}: v{v} (run npm run build after changing app.jsx)" for v in shown if v != version]
    with open(os.path.join(REPO, "README.md"), encoding="utf-8") as f:
        readme = f.read()
    stale += [f"README.md: {v}" for v in re.findall(r"source version: \*\*(\d+\.\d+\.\d+)", readme) if v != version]
    stale += [f"README.md: {v}" for v in re.findall(r"telesaved-ai_(\d+\.\d+\.\d+)_all\.deb", readme) if v != version]
    assert not stale, f"APP_VERSION is {version} but these still say otherwise: {stale}"


def test_every_import_is_known():
    unknown = {m: where for m, where in _third_party_imports().items() if m not in IMPORT_TO_DIST}
    assert not unknown, (
        f"New third-party imports {unknown}: add each to IMPORT_TO_DIST in this test and its package to the "
        "runtime requirements in build-telesaved-deb.sh (write_runtime_requirements), or the .deb won't install it.")


def test_runtime_requirements_install_every_import():
    runtime = _runtime_requirements()
    missing = sorted({d for m, d in IMPORT_TO_DIST.items() if d and m in _third_party_imports() and d not in runtime})
    assert not missing, f"build-telesaved-deb.sh runtime requirements are missing {missing}"


def test_runtime_requirements_cover_requirements_txt():
    with open(os.path.join(REPO, "requirements.txt"), encoding="utf-8") as f:
        wanted = _requirement_names(f.read().splitlines()) - INSTALLED_SEPARATELY
    missing = sorted(wanted - _runtime_requirements())
    assert not missing, (
        f"requirements.txt lists {missing} but build-telesaved-deb.sh's runtime requirements don't, "
        "so the .deb and a source install would differ")


def test_clip_pin_matches_requirements_txt():
    pin = re.compile(r"github\.com/openai/CLIP\.git@([0-9a-f]{40})")
    builder_pins = set(pin.findall(_builder()))
    with open(os.path.join(REPO, "requirements.txt"), encoding="utf-8") as f:
        req_pins = set(pin.findall(f.read()))
    assert len(builder_pins) == 1 and builder_pins == req_pins, (
        f"CLIP pins differ: builder {builder_pins}, requirements.txt {req_pins}")


def _app_dir_files():
    """Repo files app.py reads relative to its own directory: os.path.join(APP_DIR, "name")."""
    text = open(os.path.join(REPO, "app.py"), encoding="utf-8").read()
    return set(re.findall(r'os\.path\.join\(APP_DIR,\s*"([^"]+)"', text))


def test_packaged_paths_include_what_the_app_loads():
    packaged = set(_bash_array(_builder(), "PACKAGED_PATHS"))
    local_packages = {m for m in _third_party_imports() if os.path.isdir(os.path.join(REPO, m))}
    needed = {n for n in _app_dir_files() if os.path.exists(os.path.join(REPO, n))} | local_packages
    missing = sorted(n for n in needed if n.split("/")[0] not in packaged)
    assert not missing, f"app code loads {missing} from the app directory but PACKAGED_PATHS doesn't ship it"


def test_the_page_loads_only_packaged_files():
    with open(os.path.join(REPO, "frontend", "index.html"), encoding="utf-8") as f:
        html = f.read()
    loaded = re.findall(r'<(?:script|link|img)\b[^>]*?(?:src|href)="([^"]+)"', html)
    assert "/static/app.js" in loaded
    missing = sorted({f"frontend{url}" for url in loaded} - set(_bash_array(_builder(), "REQUIRED_PATHS")))
    assert not missing, f"index.html loads {missing}: add them to REQUIRED_PATHS, or the .deb could ship without them"


def test_packaged_paths_exclude_live_data():
    packaged = set(_bash_array(_builder(), "PACKAGED_PATHS"))
    # Written next to app.py at runtime on a live install; must never be packaged.
    for name in ("config.json", "telesaved_session", ".cache", "venv", "dist"):
        assert name not in packaged, f"PACKAGED_PATHS must not include live-install data: {name}"
    for name in packaged:
        assert os.path.exists(os.path.join(REPO, name)), f"PACKAGED_PATHS lists {name}, which isn't in the repo"


def test_start_client_still_points_at_the_login_helper():
    # The builder no longer patches start_client(); it checks app.py already has this fallback.
    text = open(os.path.join(REPO, "app.py"), encoding="utf-8").read()
    assert "async def start_client" in text and "telesaved-telegram-login" in text


def test_migrate_helper_runs_the_migration_module_with_the_service_stopped():
    text = _builder()
    helper = _heredoc(text, "MIGRATE_HELPER")
    assert '"$PYTHON" -m telesaved.migration --app-dir "$APP_DIR" "$@"' in helper
    assert "export|import)" in helper and 'systemctl stop "$SERVICE"' in helper
    assert "trap restart_service EXIT" in helper
    # Shipped executable, syntax-checked and present in the built package.
    for needle in ('"$package_root/usr/local/sbin/telesaved-migrate"',
                   'bash -n "$package_root/usr/local/sbin/telesaved-migrate"',
                   "./usr/local/sbin/telesaved-migrate"):
        assert needle in text, needle
    import telesaved.migration as mig
    assert callable(mig.main)


def test_upgrade_reuses_unchanged_venv_and_repair_forces_rebuild():
    text = _builder()
    installer = _heredoc(text, "RUNTIME_INSTALLER")
    assert "RUNTIME_FINGERPRINT" in installer and "STAMP_FILE" in installer
    assert "TELESAVED_FORCE_RUNTIME_REINSTALL" in installer
    # The stamp is written only after the fresh venv validated, and lives inside the venv.
    assert installer.index('validate_runtime || fail') < installer.index('> "$STAMP_FILE"')
    assert 'STAMP_FILE="$VENV_DIR/' in installer
    assert "TELESAVED_FORCE_RUNTIME_REINSTALL=1 /usr/lib/telesaved/install-runtime.sh" in _heredoc(text, "REPAIR_HELPER")


# A stand-in for both /usr/bin/python3 and the venv's python: logs pip calls, makes `-m venv` dirs.
FAKE_PYTHON = r"""#!/usr/bin/env bash
if [[ "$1" == "-c" && "$2" == *version_info* ]]; then echo 3.13; exit 0; fi
if [[ "$1" == "-m" && "$2" == "venv" ]]; then
    mkdir -p "$3/bin"; cp "$0" "$3/bin/python"; printf '#!/usr/bin/env bash\nexit 0\n' > "$3/bin/whisper"
    chmod +x "$3/bin/python" "$3/bin/whisper"; exit 0
fi
if [[ "$1" == "-m" && "$2" == "pip" ]]; then shift 2; echo "pip $*" >> "$FAKE_PIP_LOG"; exit 0; fi
if [[ "$1" == "-" ]]; then cat > /dev/null; fi
exit 0
"""


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs a POSIX bash")
def test_runtime_installer_skips_downloads_when_nothing_changed(tmp_path):
    app_dir, pip_log = tmp_path / "opt", tmp_path / "pip.log"
    (app_dir / "telesaved").mkdir(parents=True)
    (app_dir / "app.py").write_text("")
    (app_dir / "telesaved" / "x.py").write_text("")
    requirements = tmp_path / "requirements-runtime.txt"
    requirements.write_text("aiohttp==3.14.1\n")
    fake_python = tmp_path / "python3"
    fake_python.write_text(FAKE_PYTHON)
    fake_python.chmod(0o755)
    installer = _heredoc(_builder(), "RUNTIME_INSTALLER")
    installer = installer.replace('APP_DIR="/opt/telesaved"', f'APP_DIR="{app_dir}"')
    installer = installer.replace('REQUIREMENTS="/usr/lib/telesaved/requirements-runtime.txt"',
                                  f'REQUIREMENTS="{requirements}"')
    installer = installer.replace('LOG_FILE="/var/log/telesaved-runtime-install.log"',
                                  f'LOG_FILE="{tmp_path / "install.log"}"')
    script = tmp_path / "install-runtime.sh"
    script.write_text(installer)

    def run(**env):
        if pip_log.exists():
            pip_log.unlink()
        result = subprocess.run(["bash", str(script)], capture_output=True, text=True,
                                env={**os.environ, "TELESAVED_PYTHON_BIN": str(fake_python),
                                     "FAKE_PIP_LOG": str(pip_log), **env})
        assert result.returncode == 0, result.stdout + result.stderr
        installs = [l for l in pip_log.read_text().splitlines() if l.startswith("pip install")] if pip_log.exists() else []
        return result.stdout, installs

    out, installs = run()                                    # first install builds the venv
    assert installs and (app_dir / "venv" / ".telesaved-runtime.sha256").exists()
    out, installs = run()                                    # unchanged upgrade: no pip installs
    assert installs == [] and "Reused the existing TeleSaved runtime" in out
    out, installs = run(TELESAVED_FORCE_RUNTIME_REINSTALL="1")  # repair: always rebuilds
    assert installs
    requirements.write_text("aiohttp==3.14.2\n")             # a changed pin: rebuilds
    out, installs = run()
    assert installs and "Reused" not in out


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs a POSIX bash")
def test_builder_and_install_script_parse():
    for script in (BUILDER, os.path.join(REPO, "scripts", "install-telesaved-venv.sh")):
        result = subprocess.run(["bash", "-n", script], capture_output=True, text=True)
        assert result.returncode == 0, f"{script}: {result.stderr}"
