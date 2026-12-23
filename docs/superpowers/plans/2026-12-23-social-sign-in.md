# Social sign-in implementation plan

**Goal:** Google and Apple sign-in/registration configured from the admin page.
**Spec:** `docs/superpowers/specs/2026-12-23-social-sign-in-design.md`
**Constraints:** no new dependencies; `production.py` untouched; tokens in HttpOnly cookies only; CLAUDE.md §0.

- [x] 1. `runtime_config` section `social_login` (`google_enabled`, `google_client_id`, `apple_enabled`,
      `apple_services_id`) + `social_login()` helper; settings `APPLE_SERVICES_ID`.
- [x] 2. `SocialIdentity` model, migration with `google_sub` copy; erase on delete/anonymise; data export.
- [x] 3. `apps/accounts/social_auth.py`: nonce issue/consume, `verify_id_token(provider, credential, nonce)`.
- [x] 4. `apps/accounts/social_views.py`: nonce, sign-in, password-confirmed link, profile connect/disconnect.
- [x] 5. Login/register/profile UI (`al-social-signin.js`), opener policy header.
- [x] 6. Admin section and setup check.
- [x] 7. Tests `tests/test_social_signin.py`, `tests/test_social_login_config.py`; docs; CLAUDE.md.

**Review focus:** page left open past the nonce lifetime; two tabs; Apple sending the name only once;
Apple token without an email; two simultaneous first sign-ins.
