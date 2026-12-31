# User Management and RBAC

TeleSaved supports local users, groups, permissions, source access grants, and LDAP login. The initial Admin account is created through the browser-based setup wizard on first launch.

## Built-in groups

| Group | Rights |
|---|---|
| Admin | Full system access |
| Manager | Add/delete content, manage sources, grant source access, assign/disassign tags, run cleanup/duplicate jobs |
| Users | View-only library access; no Administration access |

Additional groups can be created with custom permission sets as needed.

## Changing passwords

- **Your own:** choose **Change password** at the bottom of the sidebar. You need your current password, and wrong ones count towards the sign-in limits.
- **Another user's:** choose **Administration → Users & Groups → Set password**. This needs `security.manage`. Give them the new password yourself: TeleSaved doesn't send it.

A password needs at least 8 characters. Both changes are written to the audit log, without the password. LDAP and single sign-on users have neither button, because their passwords are kept outside TeleSaved.

For scripts, use `POST /api/auth/password` with `current_password` and `new_password`, or `PUT /api/auth/users/{username}` with `password`.

## Ending someone's sessions

These sign a user out on every device at once:

- setting a new password for them (your own browser stays signed in when you change your own)
- disabling or deleting their account

LDAP and single sign-on passwords are changed outside TeleSaved, which can't notice it. To end those users' sessions, disable the account and enable it again.

## `tags.manage` permission

Admin and Manager groups have `tags.manage` by default. This grants:

- Access to the Tag Management panel (vocabulary management, suggestion queue, display mappings).
- Ability to submit inline tag suggestions from Review Studio and item detail pages.

Any custom group can be granted or revoked `tags.manage` independently.

## Source access control

Sources can be granted to individual users or groups. Backend checks are enforced on:

- Library results
- Video detail payloads
- Direct video URLs
- Thumbnails
- Previews
- Scene images

## LDAP

LDAP support includes server URI, StartTLS, a CA file, bind DN/password, user search base/filter, group search base/filter, attribute mapping, default groups, and LDAP group to TeleSaved group mappings.

To keep someone out, disable their TeleSaved account. Don't delete it: while `auto_create_users` is on (the default), a deleted LDAP user gets a new account at the next sign-in. A disabled account stays disabled until an administrator enables it.

### The LDAP server's certificate

Use an `ldaps://` address, or `ldap://` with `start_tls` on. Otherwise passwords cross the network unencrypted.

TeleSaved then checks the LDAP server's certificate, and refuses to send a password if the check fails:

- **Who signed it:** without `ca_file`, the certificate must come from an authority that the operating system trusts. For your own authority, set `ca_file` to its certificate: a PEM file on the TeleSaved server that the service can read, such as `/etc/ipa/ca.crt`. For a self-signed certificate, use that certificate. With `ca_file` set, only the authorities in that file count.
- **The name:** `server_uri` must use a name that is in the certificate. An IP address doesn't work, even if the certificate contains it.

The interface has no page for the LDAP settings yet. Use `PUT /api/auth/ldap/settings` with, for example, `{"ca_file": "/etc/ipa/ca.crt"}`; the settings you leave out don't change. `POST /api/auth/ldap/test` then tries the connection and returns the error, if any. Both need `security.manage`.

Keep one local emergency Admin account enabled even when LDAP is active. If the identity backend becomes unavailable, local login remains accessible.
