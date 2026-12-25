# TeleSaved AI: working notes for Claude

## Keep the Debian package builder current

`build-telesaved-deb.sh` is how TeleSaved is installed in production. Every patch or feature must
leave it able to build a working package. In the same change:

- **New third-party import** in `app.py` or `telesaved/`: add the pip package to the runtime
  requirements in `write_runtime_requirements` (pinned like its neighbours) and to `IMPORT_TO_DIST`
  in `tests/test_deb_builder.py`. If it also belongs in `requirements.txt`, add it there too.
- **New file or folder the app loads** from its own directory (next to `app.py`): add it to
  `PACKAGED_PATHS`. That list is an allowlist on purpose, because the builder usually runs on the
  live `/opt/telesaved`, which holds config, the Telegram session and caches.
- **New data file the app writes** next to `app.py`: make sure it is *not* in `PACKAGED_PATHS`, and
  add its name to the leak check in `validate_package_tree`.
- **CLIP pin**: change it in `requirements.txt` and the builder together.
- **Interface**: the source is `frontend/src/app.jsx`; browsers load `frontend/static/app.js`. After a
  change run `npm ci --ignore-scripts` (once) and `npm run build`, and commit both. A new file that
  `index.html` loads needs a route and a place in `INTERFACE_PATHS` in `app.py`, and an entry in
  `REQUIRED_PATHS`. Styles are in `frontend/static/app.css`. The Content-Security-Policy
  (`SECURITY_HEADERS`) blocks other hosts, inline scripts and `<style>` blocks; don't loosen it.
- **Version**: bump `APP_VERSION` in `app.py`; the builder reads it from there. Also update the
  sidebar badge and "What's new" text in `frontend/src/app.jsx` (then `npm run build`), the version line and `apt install`
  examples in `README.md`, the table in `docs/ROADMAP.md` and the `CHANGELOG.md` heading.
  `test_version_strings_match_app_version` checks the first two.
- **Release**: tag the merged version bump `vX.Y.Z` and publish a GitHub release. The
  `release-package.yml` workflow builds the `.deb` from that tag and attaches it; it fails if the
  tag and `APP_VERSION` differ. The internal APT repository pulls the attached `.deb` and its
  `.sha256` within 15 minutes (`contrib/apt-repo-sync/`), so keep both asset names unchanged.
- **New command, service setting or install step**: change the builder's helper scripts, systemd
  unit and `install-runtime.sh`, not only `systemd/` or `scripts/`.
- **Man pages**: every command in `/usr/local/sbin` and the service have a section 8 page in
  `man/`, listed in the builder's `MAN_PAGES`. A new command needs its page in the same change. A
  new or changed option, subcommand, exit code, file, `TELESAVED_*` environment variable or default
  needs its page updated too (`contrib/` scripts keep their page next to them).
  `tests/test_man_pages.py` fails on missing pages, undocumented options and variables, and
  defaults that differ from the code.

`tests/test_deb_builder.py` fails when imports, packaged paths, requirements or the CLIP pin drift.
The CI `deb-build` job builds the real package on every pull request.

## Testing and data

Never use, view or copy data from a live TeleSaved instance, including in tests or screenshots.
Use synthetic test data only: `tests/conftest.py` runs everything in a temp directory with Telegram
disabled.
