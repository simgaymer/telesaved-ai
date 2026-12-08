"""Man pages: one per installed command, and each one stays in step with the code it documents.

These tests fail when a command, option, subcommand, environment variable or default changes
without its man page. Fix the page in man/ (or contrib/), not the test.
"""

import glob
import os
import re
import shutil
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAN_DIR = os.path.join(REPO, "man")
BUILDER = os.path.join(REPO, "build-telesaved-deb.sh")
APT_SYNC = os.path.join(REPO, "contrib", "apt-repo-sync", "telesaved-apt-sync")
APT_SYNC_MAN = APT_SYNC + ".8"


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _plain(roff):
    """Roff source with escapes undone enough to search it for option and variable names."""
    return roff.replace("\\-", "-").replace("\\(aq", "'")


def _builder_array(name):
    m = re.search(rf"^{name}=\(([^)]*)\)", _read(BUILDER), re.M)
    assert m, f"{name} not found in build-telesaved-deb.sh"
    return m.group(1).split()


def _installed_commands():
    return sorted(set(re.findall(r'cat > "\$package_root/usr/local/sbin/([a-z0-9-]+)"', _read(BUILDER))))


def _all_pages():
    return sorted(glob.glob(os.path.join(MAN_DIR, "*.8"))) + [APT_SYNC_MAN]


# ── Every command has a page ──────────────────────────────────────────────────────────────────

def test_every_installed_command_and_the_service_has_a_man_page():
    commands = _installed_commands()
    assert commands, "no helper commands found in the builder"
    expected = ["telesaved"] + commands
    assert sorted(_builder_array("MAN_PAGES")) == sorted(expected), \
        "MAN_PAGES in build-telesaved-deb.sh must list the service and every /usr/local/sbin command"
    for name in expected:
        assert os.path.isfile(os.path.join(MAN_DIR, f"{name}.8")), f"man/{name}.8 is missing"


def test_no_orphan_pages_and_man_is_packaged():
    pages = sorted(os.path.basename(p)[:-2] for p in glob.glob(os.path.join(MAN_DIR, "*.8")))
    assert pages == sorted(_builder_array("MAN_PAGES")), "every man/*.8 must be listed in MAN_PAGES"
    # The builder usually runs from the installed /opt/telesaved, so man/ must be installed there too.
    assert "man" in _builder_array("PACKAGED_PATHS")


def test_builder_installs_and_checks_the_pages():
    text = _read(BUILDER)
    assert "write_man_pages\n" in text and "usr/share/man/man8" in text
    assert 'gzip -9n "$target"' in text
    assert "has no man page" in text and "is missing the ${page}(8) man page" in text


# ── Each page is well formed ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("path", _all_pages(), ids=os.path.basename)
def test_page_structure(path):
    text = _read(path)
    name = os.path.basename(path)[:-2]
    header = text.splitlines()[0]
    assert header == (f'.TH {name.upper().replace("-", chr(92) + "-")} 8 "@DATE@" '
                      f'"TeleSaved AI @APP_VERSION@" "TeleSaved AI Manual"')
    # No hyphenation, so option names and paths are never split across lines.
    assert text.splitlines()[1] == ".nh"
    for section in ("NAME", "SYNOPSIS", "DESCRIPTION", "SEE ALSO"):
        assert f"\n.SH {section}\n" in text, f"{name}.8 has no {section} section"
    name_line = text.split("\n.SH NAME\n", 1)[1].splitlines()[0]
    assert _plain(name_line).startswith(f"{name} - ")
    # Hyphens in names and options must be escaped, or man may render them as dashes or break lines.
    for line in text.splitlines():
        if not line.startswith((".TH", '.\\"')):
            assert not re.search(r"(?<!\\)-(-|[a-z])", line.replace("\\-", "")) or ".UR" in line, \
                f"{name}.8: unescaped hyphen in: {line}"


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("groff"), reason="needs groff")
@pytest.mark.parametrize("path", _all_pages(), ids=os.path.basename)
def test_page_formats_without_warnings(path, tmp_path):
    page = tmp_path / os.path.basename(path)
    page.write_text(_read(path).replace("@APP_VERSION@", "0.0.0").replace("@DATE@", "2026-01-01"))
    result = subprocess.run(["groff", "-man", "-Tutf8", "-ww", "-z", str(page)],
                            capture_output=True, text=True, env={**os.environ, "LC_ALL": "C.UTF-8"})
    assert result.returncode == 0 and result.stderr == "", result.stderr


# ── telesaved-migrate(8) documents every option ───────────────────────────────────────────────

def test_migrate_page_documents_every_command_and_option():
    import argparse

    import telesaved.migration as mig

    page = _plain(_read(os.path.join(MAN_DIR, "telesaved-migrate.8")))
    parser = mig.build_parser()
    missing = []
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for command, sub in action.choices.items():
                if f"\n.B {command}\n" not in page and f".BI {command} " not in page:
                    missing.append(f"command {command}")
                for sub_action in sub._actions:
                    if not isinstance(sub_action, argparse._HelpAction):
                        missing += [f"{command} {o}" for o in sub_action.option_strings
                                    if o.startswith("--") and o not in page]
        elif not isinstance(action, argparse._HelpAction):
            missing += [o for o in action.option_strings if o.startswith("--") and o not in page]
    for choice in mig.TELEGRAM_CHOICES:
        if f".B {choice}" not in page and f"| {choice} " not in page and f"{choice} }}" not in page:
            missing.append(f"--telegram {choice}")
    assert not missing, f"telesaved-migrate.8 doesn't document: {missing}"


# ── telesaved(8) documents every environment variable, with the code's default ───────────────

_ENV_GET = re.compile(r'os\.environ\.get\(\s*"(TELESAVED_[A-Z0-9_]+)"\s*(?:,\s*"([^"]*)")?')
_WHISPER_OPT = re.compile(r'whisper_(?:bool_)?option\(\s*"(TELESAVED_[A-Z0-9_]+)"\s*,\s*"([^"]*)"')


def _app_environment():
    """{variable: set of defaults} for every TELESAVED_* variable the application reads."""
    found = {}
    sources = [os.path.join(REPO, "app.py")] + glob.glob(os.path.join(REPO, "telesaved", "*.py"))
    for path in sources:
        text = _read(path)
        for pattern in (_ENV_GET, _WHISPER_OPT):
            for name, default in pattern.findall(text):
                found.setdefault(name, set())
                if default:
                    found[name].add(default)
    return found


def _env_entries(page):
    """{variable: text of its .TP entry} from the ENVIRONMENT section."""
    section = page.split("\n.SH ENVIRONMENT\n", 1)[1].split("\n.SH ", 1)[0]
    entries = {}
    for block in section.split("\n.TP\n")[1:]:
        head, _, body = block.partition("\n")
        for name in re.findall(r"TELESAVED_[A-Z0-9_]+", head):
            entries[name] = body
    return entries


def test_service_page_documents_every_environment_variable_and_default():
    env = _app_environment()
    assert "TELESAVED_BASE_PATH" in env and "TELESAVED_WHISPER_MODEL" in env
    entries = _env_entries(_plain(_read(os.path.join(MAN_DIR, "telesaved.8"))))
    undocumented = sorted(set(env) - set(entries))
    assert not undocumented, f"telesaved.8 ENVIRONMENT doesn't list: {undocumented}"
    stale = sorted(set(entries) - set(env))
    assert not stale, f"telesaved.8 lists variables the code no longer reads: {stale}"
    wrong = [f"{name}={default}" for name, defaults in env.items() for default in defaults
             if default not in entries[name]]
    assert not wrong, f"telesaved.8 shows a different default for: {wrong}"


def test_service_page_port_matches_the_app():
    port = re.search(r'web\.TCPSite\(runner,\s*"[^"]+",\s*(\d+)\)', _read(os.path.join(REPO, "app.py"))).group(1)
    assert re.search(rf"^\.BR? {port}\b", _read(os.path.join(MAN_DIR, "telesaved.8")), re.M)


# ── telesaved-apt-sync(8) documents every setting ─────────────────────────────────────────────

def test_apt_sync_page_documents_every_setting_and_default():
    settings = dict(re.findall(r"^([A-Z_]+)=\$\{\1:-([^}]*)\}", _read(APT_SYNC), re.M))
    assert {"GITHUB_REPO", "REPO_DIR", "UPDATE_CMD", "DRY_RUN"} <= set(settings)
    page = _plain(_read(APT_SYNC_MAN))
    section = page.split("\n.SH ENVIRONMENT\n", 1)[1].split("\n.SH ", 1)[0]
    for name, default in settings.items():
        assert f"\n.B {name}\n" in section, f"telesaved-apt-sync.8 doesn't document {name}"
        if default not in ("", "0"):
            assert default in section, f"telesaved-apt-sync.8 shows a different default for {name}={default}"
