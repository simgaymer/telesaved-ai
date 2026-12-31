# Security claims and their tests

Every security claim in `CHANGELOG.md`, with the test that fails if it stops being true. `Since` is the version that made the claim; "Next" is the version after 5.2.2.

Add a row when a change makes a new claim. `tests/test_security_claims.py` fails when a test named here no longer exists. It can't tell whether the test still checks enough, so read the row before you change one of these tests.

Names are written as `file.test`, without `.py`.

## Signing in and sessions

| Claim | Since | Test |
| --- | --- | --- |
| The first administrator can be created only once, with the code from the server's log | 4.4.0, Next | `test_setup_code.test_no_account_without_the_code`, `test_setup_code.test_the_code_creates_the_account_once`, `test_setup_code.test_no_page_shows_the_code`, `test_setup_code.test_every_start_has_a_new_code` |
| Without accounts, the API and all media are closed | 4.4.0, Next | `test_rbac_http.test_no_users_requires_bootstrap`, `test_setup_code.test_media_stays_closed_while_there_are_no_accounts` |
| A damaged `auth.json` never lets a visitor create an administrator, and setup doesn't overwrite it | Next | `test_accounts_file.test_a_damaged_file_is_an_error`, `test_accounts_file.test_the_service_does_not_start_without_its_accounts`, `test_accounts_file.test_setup_does_not_overwrite_damaged_accounts` |
| Without signing in, nothing but the sign-in page answers, and the setup page until the first account exists | 4.4.0 | `test_rbac_http.test_unauthenticated_requires_login`, `test_route_coverage.test_public_paths_match_middleware` |
| Passwords are stored salted and hashed | 4.4.0 | `test_auth_unit.test_hash_password_is_salted_pbkdf2` |
| Local sign-in works, and refuses wrong passwords and disabled users | 4.5.16 | `test_rbac_http.test_login_ok_sets_cookie`, `test_rbac_http.test_login_wrong_password`, `test_rbac_http.test_login_disabled_user_rejected` |
| The sign-in cookie is `Secure` over HTTPS, also behind a proxy | 4.5.7, 4.5.16 | `test_auth_unit.test_make_auth_response_secure_follows_https`, `test_rbac_http.test_login_behind_tls_proxy_sets_secure_cookie`, `test_rbac_http.test_bootstrap_behind_tls_proxy_sets_secure_cookie`, `test_oidc.test_callback_cookie_is_secure_behind_tls_proxy` |
| Plain HTTP installs can still sign in | 4.5.16 | `test_rbac_http.test_cookie_only_session_over_plain_http` |
| Scripts can't read the sign-in cookie | 4.5.7 | `test_auth_unit.test_make_auth_response_cookie_flags` |
| Tokens in an address are not accepted | 4.5.7 | `test_security_claims.test_the_unlock_token_is_not_accepted_in_an_address`, `test_security_claims.test_the_sign_in_token_is_not_accepted_in_an_address` |
| Expired sessions are refused, and their number stays bounded | 4.5.9 | `test_auth_unit.test_expired_session_rejected_and_dropped`, `test_auth_unit.test_session_eviction_cap` |
| A new password signs that user out everywhere else, and ends their PIN unlocks there | Next | `test_rbac_http.test_a_new_password_signs_the_user_out_everywhere`, `test_rbac_http.test_your_own_new_password_keeps_only_this_session`, `test_privacy_pin.test_a_new_password_ends_the_users_other_unlocks` |
| Changing your own password needs the current one, and signs you out everywhere else | Next | `test_password_change.test_every_local_user_can_change_their_own_password`, `test_password_change.test_a_refused_change_changes_nothing`, `test_password_change.test_it_needs_a_session` |
| Wrong current passwords count towards the sign-in limits | Next | `test_password_change.test_wrong_current_passwords_count_as_failed_sign_ins`, `test_password_change.test_failed_sign_ins_count_here_too` |
| Passwords can't be changed while TeleSaved is locked with the PIN | Next | `test_password_change.test_it_is_closed_while_the_pin_is_locked` |
| TeleSaved doesn't set passwords for LDAP and single sign-on users | Next | `test_password_change.test_passwords_kept_elsewhere_cannot_be_set` |
| Password changes are in the audit log, without the password | Next | `test_password_change.test_a_password_change_is_logged_without_the_password` |
| Sessions of a disabled or deleted user end, and don't come back with the account | Next | `test_rbac_http.test_disabled_user_session_dropped`, `test_rbac_http.test_old_sessions_do_not_come_back_with_the_account` |
| Expired PIN unlocks are cleaned up | 4.5.9 | `test_security_claims.test_expired_unlocks_are_dropped` |
| 10 failures for one username from one address block only that pair | 4.5.7, Next | `test_signin_limits.test_limits_are_the_documented_ones`, `test_signin_limits.test_user_is_blocked_from_one_address` |
| 50 failures from one address block password sign-ins from it | Next | `test_signin_limits.test_address_is_blocked_after_failing_across_usernames` |
| People already signed in aren't affected by a block | Next | `test_security_claims.test_a_blocked_address_keeps_people_signed_in` |
| Lockouts are in the audit log | Next | `test_signin_limits.test_user_is_blocked_from_one_address`, `test_privacy_pin.test_lockout_refuses_the_right_pin_and_only_that_user` |
| `X-Forwarded-For` counts only from a listed proxy | Next | `test_signin_limits.test_forwarded_header_is_ignored_by_default`, `test_signin_limits.test_client_address` |
| A failed sign-in doesn't show whether the username exists | Next | `test_signin_limits.test_answer_does_not_reveal_whether_the_username_exists` |

## Single sign-on and LDAP

| Claim | Since | Test |
| --- | --- | --- |
| Single sign-on uses `state`, nonce and PKCE (S256) | 4.5.16 | `test_oidc.test_login_redirects_to_idp_with_state_nonce_and_pkce`, `test_oidc.test_wrong_pkce_verifier_fails_exchange`, `test_oidc.test_provider_without_s256_is_config_error` |
| A `state` works once, for 10 minutes, in the same browser | 4.5.16 | `test_oidc.test_reused_state_is_refused`, `test_oidc.test_expired_state_is_refused`, `test_oidc.test_callback_without_state_cookie_is_refused` |
| ID tokens are fully checked | 4.5.16 | `test_oidc.test_bad_id_token_is_refused`, `test_oidc.test_callback_iss_param_mismatch_is_refused` |
| Single sign-on never takes over a local account | 4.5.16 | `test_oidc.test_local_password_user_is_never_merged`, `test_oidc.test_different_subject_with_same_username_is_refused` |
| A disabled single sign-on user can't sign in, also with a new username | 4.5.16, Next | `test_oidc.test_disabled_oidc_user_is_refused_and_stays_disabled`, `test_oidc.test_a_disabled_user_with_a_new_username_is_refused`, `test_oidc.test_disabling_one_of_two_accounts_keeps_the_person_out` |
| The client secret is never returned or logged | 4.5.16 | `test_oidc.test_settings_never_return_client_secret`, `test_oidc.test_callback_logs_never_contain_code_or_secret` |
| LDAP sign-in checks the user's own password | 4.4.1 | `test_security_claims.test_ldap_sign_in_checks_the_users_own_password`, `test_security_claims.test_ldap_sign_in_is_refused` |
| A disabled LDAP user can't sign in, and neither signing in nor syncing enables the account again | Next | `test_security_claims.test_a_disabled_ldap_user_cannot_sign_in`, `test_security_claims.test_syncing_a_disabled_ldap_user_keeps_them_disabled` |
| What the user types can't change an LDAP search | 4.4.1 | `test_security_claims.test_ldap_filters_escape_what_the_user_typed` |
| With StartTLS on, it starts before a password is sent | 4.4.1 | `test_security_claims.test_ldap_starts_tls_before_any_password` |
| Over `ldaps://` and StartTLS, no password is sent to an LDAP server whose certificate isn't trusted or has another name | Next | `test_ldap_tls.test_a_server_with_the_wrong_certificate_gets_no_password`, `test_ldap_tls.test_a_missing_ca_file_is_an_error` |
| LDAP never takes over a local account | 4.4.1 | `test_security_claims.test_ldap_does_not_take_over_a_local_account` |
| The LDAP bind password is never returned | 4.4.1 | `test_security_claims.test_ldap_bind_password_is_never_returned` |

## Permissions and sources

| Claim | Since | Test |
| --- | --- | --- |
| Each group can do only what its permissions allow | 4.4.0 | `test_rbac_http.test_middleware_enforces_route_map_per_group`, `test_auth_unit.test_default_group_permissions_pinned` |
| Every route has a reviewed permission | 4.5.16 | `test_route_coverage.test_every_api_route_is_listed`, `test_route_coverage.test_route_permission` |
| No permissions means no access | 4.5.9 | `test_auth_unit.test_normalize_permission_list_has_no_fallback`, `test_rbac_http.test_group_update_keeps_empty_permission_list` |
| Lists, search, similar items and collections show only granted sources | 4.5.16 | `test_source_acl.test_library_hides_ungranted_sources`, `test_source_acl.test_librarian_hides_ungranted_sources`, `test_source_acl.test_similar_items_hide_ungranted_sources`, `test_source_acl.test_item_detail_similar_hides_ungranted_sources`, `test_source_acl.test_collection_items_filtered_and_no_longer_500` |
| Scene detection checks source access | 4.5.17 | `test_item_detail_tabs.test_scene_detection_checks_source_access` |
| AI Tag Studio shows only granted sources and needs an administrator | 4.5.19 | `test_tag_studio.test_overview_only_counts_visible_paths`, `test_tag_studio.test_overview_needs_system_admin` |
| Model proposals follow source access | 5.0.0 | `test_tag_studio_phase4.test_stale_and_hidden_proposals`, `test_tag_studio_phase4.test_decide_validates_and_needs_admin` |
| Codec details need source access | 5.1.0 | `test_review_player.test_media_info_errors` |
| Queueing a playback copy needs `content.manage` | 5.1.0 | `test_playback_copies.test_request_copy_from_player` |

## Files

| Claim | Since | Test |
| --- | --- | --- |
| Media routes never serve TeleSaved's own files, to anyone | 5.2.1 | `test_media_routes.test_own_files_are_never_served`, `test_media_routes.test_own_files_are_not_served_to_privileged_users_either` |
| Media routes serve only videos in the library and files made from them | 5.2.1 | `test_media_routes.test_files_on_disk_but_not_in_the_library_are_refused` |
| Every media route, including `/playback/`, follows source access and answers 404 | 5.1.0, 5.2.1 | `test_media_routes.test_library_media_follows_the_source_grant` |
| An image two videos could own needs access to both | 5.2.1 | `test_media_routes.test_images_two_videos_could_own_need_access_to_both`, `test_media_routes.test_frames_shared_by_two_videos_need_access_to_both` |
| Paths can't leave the media folders | 4.5.4 | `test_media_routes.test_images_only_come_from_their_own_folder` |
| Backup downloads can't leave the backup folder | 4.5.5 | `test_security_claims.test_backup_downloads_stay_in_the_backup_folder` |
| A backup with unexpected files is refused | 4.0.0 | `test_security_claims.test_a_backup_with_other_files_is_refused` |

## Browser

| Claim | Since | Test |
| --- | --- | --- |
| The browser runs and loads only what TeleSaved serves, and no other site can frame it | Next | `test_security_headers.test_the_policy_allows_only_telesaved_itself`, `test_browser_pages.test_every_page_opens_without_errors` |
| Every response carries the rules, including files and errors | Next | `test_security_headers.test_every_route`, `test_security_headers.test_files_ranges_and_errors` |
| No code comes from another site (replaces the 4.5.4 integrity hashes) | Next | `test_deb_builder.test_the_page_loads_only_packaged_files` |

## Privacy PIN

| Claim | Since | Test |
| --- | --- | --- |
| Wrong PINs lock that user out, from 1 minute up to 1 hour | Next | `test_privacy_pin.test_fifth_wrong_pin_locks_and_the_wait_doubles_up_to_an_hour`, `test_privacy_pin.test_lockout_refuses_the_right_pin_and_only_that_user` |
| An administrator's password ends the wait but doesn't unlock | Next | `test_privacy_pin.test_admin_password_ends_the_wait_but_does_not_unlock`, `test_privacy_pin.test_who_cannot_end_the_wait` |
| Scripts can't read the unlock cookie | Next | `test_privacy_pin.test_every_signed_in_user_can_unlock_and_the_token_stays_out_of_reach` |
| An unlock belongs to one user and ends at sign-out | Next | `test_privacy_pin.test_an_unlock_belongs_to_one_user_and_ends_at_sign_out` |
| It locks again after the set time without activity | Next | `test_privacy_pin.test_an_unlock_expires_without_requests`, `test_browser_pages.test_privacy_pin` |
| User management is closed and source names are hidden while locked | Next | `test_privacy_pin.test_nothing_else_works_while_locked`, `test_privacy_pin.test_source_names_are_hidden_while_locked` |

## Server, package and moving

| Claim | Since | Test |
| --- | --- | --- |
| Once an account exists, only an administrator can use the setup page's calls and the installation checks | Next | `test_setup_save.test_with_an_account_only_an_admin_uses_the_setup_calls` |
| Only an administrator can save the setup page | 5.2.2 | `test_setup_save.test_only_an_admin_saves_the_settings` |
| `bind_host` limits the addresses, and a mistake never opens more | Next | `test_listen.test_answers_only_on_the_chosen_address`, `test_listen.test_no_usable_address_stops_the_start`, `test_listen.test_a_typing_mistake_in_config_json_does_not_open_every_address` |
| The listed administrator actions are in the audit log, without passwords | 4.5.11 | `test_security_claims.test_admin_actions_are_in_the_audit_log` |
| Changes to LDAP and single sign-on settings are in the audit log, without secrets | Next | `test_audit_log.test_sign_in_settings_are_logged_without_secrets` |
| Restoring a backup never removes audit log entries | Next | `test_audit_log.test_restoring_a_backup_keeps_the_audit_log`, `test_audit_log.test_a_backup_from_before_the_audit_log_keeps_it_too` |
| Backups, and the copies made before a restore, have the newest changes | Next | `test_audit_log.test_backups_have_the_newest_changes` |
| A damaged backup changes nothing | Next | `test_audit_log.test_a_damaged_backup_changes_nothing` |
| Only administrators can read the audit log | 4.5.11 | `test_rbac_http.test_manager_forbidden_admin` |
| The service runs as its own user, not as root | 4.5.0 | `test_security_claims.test_the_service_does_not_run_as_root` |
| The package never contains the server's own data | 4.5.16 | `test_deb_builder.test_packaged_paths_exclude_live_data` |
| A release is built from a tag that matches its version, with a checksum | 4.5.17 | `test_security_claims.test_a_release_is_built_from_a_matching_tag_with_a_checksum` |
| The APT server adds a package only if its checksum and fields match | 4.7.1 | `test_apt_repo_sync.test_checksum_mismatch_adds_nothing`, `test_apt_repo_sync.test_wrong_package_inside_the_deb_is_refused` |
| A bundle holds the Telegram login only if asked | 4.7.0 | `test_security_claims.test_a_bundle_has_no_telegram_login_unless_asked` |
| An export uses only a private folder | 4.7.2 | `test_migration.test_export_refuses_open_folder_it_cannot_make_private` |
| An import refuses a damaged or unsafe bundle | 4.6.1 | `test_migration.test_verify_detects_corruption_and_import_rejects_it`, `test_migration.test_unfinished_or_unsafe_bundle_is_refused` |
