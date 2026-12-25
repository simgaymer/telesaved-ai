# Security Policy

TeleSaved AI is a self-hosted application and may index sensitive media and Telegram metadata.

## Do not commit secrets or runtime data

Never commit:

- `config.json`
- Telegram `.session` files
- `auth.json`
- `state.json`, `settings.json`, `feedback.json`, `jobs.json`
- `telesaved.db` and SQLite sidecar files
- logs
- downloaded media
- thumbnails, previews, scene images, audio/transcript data
- trash and backups

## Authentication

Create a strong local Admin password on first run. If LDAP is enabled, keep a local emergency Admin account available.

### Sign-in limits

Failed password sign-ins are limited over any 5 minutes:

- After 10 failures for one username from one address, that address can't sign in as that user, even with the right password. The same user can still sign in from another address.
- After 50 failures from one address, no one can sign in with a password from it. People who are already signed in stay signed in.

The answer is then `429` with a `Retry-After` time. Lockouts are written to the audit log. The limits cover local and LDAP passwords. With single sign-on the identity provider checks the password, so set limits there too. IPv6 addresses are counted by /64 network. The counts are kept in memory, so restarting the service clears them.

There is no limit per username alone, because anyone could use it to lock a user out. So guesses spread over many addresses are slowed down only per address: use strong passwords, and don't put the sign-in page on the open internet.

Behind a reverse proxy or tunnel, set `trusted_proxies` (see `docs/CONFIGURATION.md`), or all visitors count as one address.

## Network exposure

TeleSaved is intended for trusted self-hosted environments. Place it behind a reverse proxy, VPN, or access-controlled network boundary before exposing it beyond a LAN.

## Browser protections

Every response carries `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and a Content-Security-Policy. The policy lets the browser load scripts, styles, images and video only from TeleSaved, blocks inline scripts and styles, and stops other sites from showing TeleSaved in a frame. If your reverse proxy adds its own Content-Security-Policy, the browser applies both.

## Reporting issues

For private deployments, report security issues directly to the repository owner/maintainer rather than opening a public issue containing secrets, logs, or media paths.
