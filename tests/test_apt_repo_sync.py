"""contrib/apt-repo-sync/telesaved-apt-sync: adds new GitHub releases to a local APT repository.

Runs the real script against a fake `curl` that serves synthetic releases and synthetic .deb files;
nothing touches the network or a real repository.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYNC = os.path.join(REPO, "contrib", "apt-repo-sync", "telesaved-apt-sync")

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or not all(shutil.which(t) for t in ("bash", "dpkg-deb", "jq", "flock")),
    reason="needs bash, dpkg-deb, jq and flock",
)

FAKE_CURL = """#!/usr/bin/env bash
out=""; url=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out="$2"; shift 2 ;;
    -H|--proto|--retry|--retry-delay|--max-time) shift 2 ;;
    https://*) url="$1"; shift ;;
    *) shift ;;
  esac
done
echo "$url" >> "$FAKE_DIR/requests.log"
case "$url" in
  https://api.github.com/*) src="$FAKE_DIR/releases.json" ;;
  https://downloads.invalid/*) src="$FAKE_DIR/files/${url##*/}" ;;
  *) exit 22 ;;
esac
[ -f "$src" ] || exit 22
cp "$src" "$out"
"""


def _deb(dest, version, package="telesaved-ai"):
    root = dest / f"build-{package}-{version}"
    (root / "DEBIAN").mkdir(parents=True)
    (root / "DEBIAN" / "control").write_text(
        f"Package: {package}\nVersion: {version}\nArchitecture: all\n"
        "Maintainer: Test <test@example.invalid>\nDescription: synthetic test package\n")
    out = dest / f"telesaved-ai_{version}_all.deb"
    subprocess.run(["dpkg-deb", "--build", "--root-owner-group", str(root), str(out)],
                   check=True, capture_output=True)
    return out


def _release(version, files, *, with_sum=True, prerelease=False):
    names = [f"telesaved-ai_{version}_all.deb"] + ([f"telesaved-ai_{version}_all.deb.sha256"] if with_sum else [])
    return {"tag_name": f"v{version}", "draft": False, "prerelease": prerelease,
            "assets": [{"name": n, "browser_download_url": f"https://downloads.invalid/{n}"} for n in names]}


@pytest.fixture
def env(tmp_path):
    fake = tmp_path / "fake"
    (fake / "files").mkdir(parents=True)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "curl").write_text(FAKE_CURL)
    (bindir / "curl").chmod(0o755)
    repo = tmp_path / "apt"
    (repo / "pool/main/t/telesaved-ai").mkdir(parents=True)
    update = tmp_path / "update-apt-repo"
    update.write_text(f"#!/usr/bin/env bash\necho run >> {tmp_path / 'update.log'}\n")
    update.chmod(0o755)
    return {"tmp": tmp_path, "fake": fake, "repo": repo, "pool": repo / "pool/main/t/telesaved-ai",
            "update_log": tmp_path / "update.log",
            "env": {**os.environ, "PATH": f"{bindir}:{os.environ['PATH']}", "FAKE_DIR": str(fake),
                    "REPO_DIR": str(repo), "UPDATE_CMD": str(update)}}


def _publish(env, version, *, good_sum=True, package="telesaved-ai"):
    deb = _deb(env["fake"] / "files", version, package)
    digest = hashlib.sha256(deb.read_bytes()).hexdigest() if good_sum else "0" * 64
    (env["fake"] / "files" / f"{deb.name}.sha256").write_text(f"{digest}  {deb.name}\n")


def _releases(env, releases):
    (env["fake"] / "releases.json").write_text(json.dumps(releases))


def _run(env, **extra):
    return subprocess.run(["bash", SYNC], env={**env["env"], **extra}, capture_output=True, text=True)


def test_adds_new_releases_once_and_reindexes(env):
    for v in ("4.6.0", "4.7.0"):
        _publish(env, v)
    (env["pool"] / "telesaved-ai_4.6.0_all.deb").write_bytes(b"already in the pool")
    _releases(env, [_release("4.7.0", None), _release("4.6.0", None),
                    _release("4.8.0", None, prerelease=True)])
    result = _run(env)
    assert result.returncode == 0, result.stderr
    assert "v4.7.0: added" in result.stdout
    # The existing package is left alone, the prerelease ignored, and the repo re-signed once.
    assert (env["pool"] / "telesaved-ai_4.6.0_all.deb").read_bytes() == b"already in the pool"
    assert sorted(p.name for p in env["pool"].iterdir()) == ["telesaved-ai_4.6.0_all.deb", "telesaved-ai_4.7.0_all.deb"]
    assert env["update_log"].read_text().count("run") == 1
    # A second run has nothing to do and doesn't re-sign.
    again = _run(env)
    assert again.returncode == 0 and "Up to date" in again.stdout
    assert env["update_log"].read_text().count("run") == 1


def test_checksum_mismatch_adds_nothing(env):
    _publish(env, "4.7.0", good_sum=False)
    _releases(env, [_release("4.7.0", None)])
    result = _run(env)
    assert result.returncode != 0 and "checksum mismatch" in result.stderr
    assert list(env["pool"].iterdir()) == []
    assert not env["update_log"].exists()


def test_wrong_package_inside_the_deb_is_refused(env):
    _publish(env, "4.7.0", package="something-else")
    _releases(env, [_release("4.7.0", None)])
    result = _run(env)
    assert result.returncode != 0 and "Package=something-else" in result.stderr
    assert list(env["pool"].iterdir()) == []


def test_release_without_checksum_waits(env):
    _publish(env, "4.7.0")
    _releases(env, [_release("4.7.0", None, with_sum=False)])
    result = _run(env)
    assert result.returncode == 0 and "will retry next run" in result.stdout
    assert list(env["pool"].iterdir()) == []


def test_dry_run_and_min_version(env):
    for v in ("4.5.20", "4.7.0"):
        _publish(env, v)
    _releases(env, [_release("4.7.0", None), _release("4.5.20", None)])
    result = _run(env, DRY_RUN="1", MIN_VERSION="4.6.0")
    assert result.returncode == 0, result.stderr
    assert "v4.7.0: would add" in result.stdout and "4.5.20" not in result.stdout
    assert "Dry run: nothing changed." in result.stdout
    assert list(env["pool"].iterdir()) == [] and not env["update_log"].exists()
    # Only the releases list was fetched.
    assert all("api.github.com" in line for line in (env["fake"] / "requests.log").read_text().split())
