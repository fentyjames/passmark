# Google and Apple sign-in with an admin section (approved 2026-12-23)

**Why:** the owner wants to paste each provider's key on an admin page and have sign-in and
registration work, without editing `.env` and without owning an Apple device.

## Decisions
- Google (OpenID Connect ID token) and Sign in with Apple (popup, ID token). Only public IDs are
  needed: Google Client ID, Apple Services ID. No secret is stored. An Apple private key is only for
  server-to-server extras (token revocation), is out of scope, and must never go in the database.
- New `social_login` section on `/admin-tools/system-config/`: on/off + ID per provider. Saved in
  `SystemConfig`, cache cleared on save, audit-logged, platform-config permission only. `.env`
  `GOOGLE_OAUTH_CLIENT_ID` / `APPLE_SERVICES_ID` stay the fallback when a field is empty.
- "Check setup" reports pass/fail codes only.
- Tokens: signature, issuer, audience, expiry and a single-use nonce bound to the browser by an
  HttpOnly cookie. An unverified email is never used.
- Matching: provider ID first. A verified email that matches an existing account **never links by
  itself**: the person confirms with their PassMark password. Accounts without a password sign in
  the way they already do and connect the provider from their profile.
- Provider IDs move to a `SocialIdentity` table (unique per provider+ID and per user+provider);
  existing `metadata.google_sub` links are migrated.
- Unchanged: MFA challenge, session limits, lockout, PIN-account refusal, teacher/institution sign-ups
  use the form.
- Apple relay addresses are valid. The setup steps explain registering the sending domain.
- Apple refuses localhost and IP addresses, so its button is hidden there.
- `Cross-Origin-Opener-Policy: same-origin-allow-popups` on login, register and profile only.

## Approaches considered
1. Extend the existing Google ID-token code (chosen): keeps cookies, MFA and session limits.
2. django-allauth: brings a second login flow beside the existing one.
3. Apple authorization-code flow: needs a private key and rotating client secret for no gain here.
