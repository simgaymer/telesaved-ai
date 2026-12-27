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

Creating the first administrator needs a setup code that TeleSaved writes only to its log, so a visitor can't claim a server without accounts. Anyone who can read the log can see it, so don't share logs before the first account exists.

Create a strong local Admin password on first run. If LDAP is enabled, keep a local emergency Admin account available.

### Sign-in limits

Failed password sign-ins are limited over any 5 minutes:

- After 10 failures for one username from one address, that address can't sign in as that user, even with the right password. The same user can still sign in from another address.
- After 50 failures from one address, no one can sign in with a password from it. People who are already signed in stay signed in.

The answer is then `429` with a `Retry-After` time. Lockouts are written to the audit log. The limits cover local and LDAP passwords. With single sign-on the identity provider checks the password, so set limits there too. IPv6 addresses are counted by /64 network. The counts are kept in memory, so restarting the service clears them.

There is no limit per username alone, because anyone could use it to lock a user out. So guesses spread over many addresses are slowed down only per address: use strong passwords, and don't put the sign-in page on the open internet.

Behind a reverse proxy or tunnel, set `trusted_proxies` (see `docs/CONFIGURATION.md`), or all visitors count as one address.

### Privacy PIN

The PIN (**Administration → System → Privacy PIN**, off by default) hides the library on a shared device. It comes on top of signing in and doesn't replace it.

- After 5 wrong PINs, that user is locked out for 1 minute. Each further wrong PIN doubles the wait, up to 1 hour, and the right PIN is refused during it. Wrong PINs are forgotten after a day without one. The settings check counts towards the same limit.
- An administrator with a local password can end their own wait with it. Wrong passwords there count as failed sign-ins.
- Lockouts, ended lockouts and changed PIN settings are written to the audit log.
- The unlock cookie is `HttpOnly`, `SameSite=Strict`, and `Secure` over HTTPS. The unlock is valid only for the user who entered the PIN.

The PIN doesn't encrypt anything: whoever can read the server's files can read the library. `settings.json` holds a hash of the PIN, and a short PIN can be worked out from it, so don't reuse one from elsewhere and keep backups private.

## Network exposure

TeleSaved is intended for trusted self-hosted environments. Place it behind a reverse proxy, VPN, or access-controlled network boundary before exposing it beyond a LAN.

By default it answers on all IPv4 addresses of the server. Limit that with `bind_host` (see `docs/CONFIGURATION.md`) before you let others onto a network that reaches the server. A mistake in `bind_host` never opens more addresses than it names: without one usable address, TeleSaved doesn't start.

## Browser protections

Every response carries `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and a Content-Security-Policy. The policy lets the browser load scripts, styles, images and video only from TeleSaved, blocks inline scripts and styles, and stops other sites from showing TeleSaved in a frame. If your reverse proxy adds its own Content-Security-Policy, the browser applies both.

## Reporting issues

For private deployments, report security issues directly to the repository owner/maintainer rather than opening a public issue containing secrets, logs, or media paths.

## How this is tested

[docs/SECURITY_TESTS.md](docs/SECURITY_TESTS.md) lists each security claim with the test that checks it.
