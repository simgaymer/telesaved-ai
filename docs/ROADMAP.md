# Roadmap

Completed bundle roadmap:

| Version | Bundle |
|---|---|
| 4.0.0 | Platform Foundation |
| 4.1.0 | Source & Telegram Intelligence |
| 4.2.0 | Cleanup, Review, and Duplicate Intelligence |
| 4.3.0 | Library Experience & Power User UX |
| 4.4.0 | Local User Management, RBAC, and Source ACL |
| 4.4.1 | LDAP Identity Backend |
| 4.4.2 | Advanced Granular Search |
| 4.5.0 | Foundation + Classification Core |
| 4.5.1 | AI Librarian UI + Audio Intelligence 2.0 |
| 4.5.2 | P0 Smoke Test + Transcript Save Endpoint |
| 4.5.3 | P1 Stabilisation + Gap Fixes |
| 4.5.4 | High-Priority Security + Reliability Fixes |
| 4.5.5 | Medium-Priority Gap Fixes |
| 4.5.6 | Tier 1 Modular Refactor — Serializers extracted |
| 4.5.7 | Ship-blocker Security + UX Fixes |
| 4.5.8 | Tier 2 Modular Refactor + Backlog Sweep |
| 4.5.9 | FAISS disk persistence + reliability fixes |
| 4.5.10 | Tier 2 Modular Refactor: state.py extracted |
| 4.5.11 | Admin audit log |
| 4.5.12 | Tier 2 Modular Refactor: pipeline.py extracted |
| 4.5.15 | Tier 2 Modular Refactor: COMPLETE (auth.py, jobs.py, sources.py extracted) |
| 4.5.16 | OIDC single sign-on, Sources page controls, admin screen and packaging fixes |
| 4.5.17 | Video page tabs fixed (tag confidences, transcripts, scenes), release packages |
| 4.5.18 | Faster package upgrades (unchanged Python venv is reused) |
| 4.5.19 | AI Tag Studio, phase 1 (see the AI; Review Studio records training labels) |
| 4.5.20 | AI Tag Studio, phase 2 (tune thresholds, weights and prompts) |
| 4.6.0 | AI Tag Studio, phase 3 (raw scores, instant weights, a learned model per tag) |
| 4.6.1 | Move a library to a new server (`telesaved-migrate`); NudeNet signals and audio language kept across saves |
| 4.7.0 | Merge a library into a running server (`telesaved-migrate import --merge`), with a choice of Telegram login |
| 4.7.1 | Man pages for the service and every command; releases published to a self-hosted APT repository |
| 4.7.2 | `telesaved-migrate export` stops with a clear message, not a crash, on NFS shares with root_squash |
| 5.0.0 | AI Tag Studio, phase 4 (model proposals in Review Studio); the AI Tag Studio spec is complete |
| 5.0.1 | Source lookups are cached and capped at 5 automatic tries per run, FloodWait is honoured, and the Sources page has Retry now |
| 5.1.0 | Review Studio names the codec when a browser can't show a video's picture; browser playback copies (H.264, GPU or CPU encoded) for HEVC and other hard-to-play videos |
| 5.2.0 | Concurrent downloads (default 3, 1–10 in System settings): startup sync and backfills download side by side; a FloodWait during a download stops further downloads |
| 5.2.1 | Security fix: media routes serve only library videos and the files made from them, never TeleSaved's own files |
| 5.2.2 | The setup wizard can be completed on a new server; thumbnails show for names with `#`, `?` or `%`; browser tests for every page |
| 5.3.0 | Security release before inviting friends: every finding of a security review fixed, a test for every security claim, sign-in limits by address, a working privacy PIN, password changes in the interface, a choice of listening addresses, no CDN, complete metadata backups |

Recommended next priorities:

1. ~~SSO/OIDC integration.~~ **Done** (4.5.16, PR #8): OpenID Connect login with Authorization Code + PKCE, documented for Keycloak federating FreeIPA. See [OIDC.md](OIDC.md).
2. ~~CDN vendoring.~~ **Done** (5.3.0): the interface is compiled ahead of time and served by TeleSaved, with no CDN.
3. Media Health and Repair Center.
4. Performance optimization and scaling guidance (resource requirements per library size).
5. Backup/restore 2.0 — automated schedule + restore procedure.
6. SQLite write queue abstraction (future Postgres migration path).
7. Per-segment transcript undo (↺ icon in Audio Intelligence).
8. `⌘K` keyboard shortcut for AI Librarian.
