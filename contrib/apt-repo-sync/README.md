# Publish releases to a local APT repository

`telesaved-apt-sync` keeps a self-hosted, signed APT repository up to date with TeleSaved releases.
It runs **on the repository server** and pulls from GitHub, so it needs no self-hosted runner, no
inbound access from the internet and no GitHub secret. This matters because this repository is
public: a self-hosted runner could be targeted by workflows from fork pull requests.

Every 15 minutes the timer:

1. reads the public releases list for `simgaymer/telesaved-ai`;
2. for each published, non-prerelease `vX.Y.Z` release whose `telesaved-ai_X.Y.Z_all.deb` isn't in
   the pool yet, downloads the `.deb` and its `.sha256` (both attached by `release-package.yml`);
3. checks the SHA-256, and that the package's `Package`, `Version` and `Architecture` fields match;
4. places it in the pool, then runs the repository's own re-index-and-sign command once.

A release whose `.deb` isn't attached yet is retried on the next run. A checksum or control-field
mismatch stops the run without changing the repository.

## Requirements

An APT repository laid out as `pool/` + `dists/` and a command that rebuilds and signs its indexes
(for example `apt-ftparchive` + `gpg`). The server needs `curl`, `jq`, `flock` and `dpkg-deb`.

## Install

On the repository server, as root:

```bash
install -m 0755 telesaved-apt-sync /usr/local/sbin/
install -m 0644 telesaved-apt-sync.service telesaved-apt-sync.timer /etc/systemd/system/
install -d /usr/local/share/man/man8
sed -e "s/@APP_VERSION@/$(git describe --tags --abbrev=0 2>/dev/null || echo current)/" \
    -e "s/@DATE@/$(date -u +%Y-%m-%d)/" telesaved-apt-sync.8 | gzip -9n > /usr/local/share/man/man8/telesaved-apt-sync.8.gz
systemctl daemon-reload
DRY_RUN=1 /usr/local/sbin/telesaved-apt-sync     # shows what it would add
systemctl enable --now telesaved-apt-sync.timer   # first run adds every missing release
```

## Settings

Defaults suit a repository at `/var/www/html/apt` re-signed by `/usr/local/bin/update-apt-repo`.
Override them in `/etc/default/telesaved-apt-sync`:

| Variable | Default | Meaning |
|---|---|---|
| `GITHUB_REPO` | `simgaymer/telesaved-ai` | Where releases are published |
| `REPO_DIR` | `/var/www/html/apt` | Root of the APT repository |
| `POOL_SUBDIR` | `pool/main/t/telesaved-ai` | Where the packages go |
| `UPDATE_CMD` | `/usr/local/bin/update-apt-repo` | Re-index and sign the repository |
| `MIN_VERSION` | `0.0.0` | Ignore older releases |

The service runs as root, because the signing key is usually root's, with the rest of the system
read-only apart from the repository and `/root/.gnupg`. If your key lives elsewhere, add its folder
to `ReadWritePaths=` with `systemctl edit telesaved-apt-sync.service`.

## Check it

```bash
systemctl list-timers telesaved-apt-sync.timer
journalctl -u telesaved-apt-sync.service -n 20
```

Clients install as usual: `sudo apt update && sudo apt install telesaved-ai`.
