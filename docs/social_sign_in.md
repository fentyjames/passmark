# Google and Apple sign-in

People can sign in or register with Google or Apple. A platform administrator enters each
provider's **public** ID on `/admin-tools/system-config/` → *Google and Apple sign-in*. The button
appears on `/login/`, `/register/` and `/profile/` as soon as it is saved.

| Provider | What to enter | `.env` fallback | Cost |
|---|---|---|---|
| Google | OAuth **Client ID** (`….apps.googleusercontent.com`) | `GOOGLE_OAUTH_CLIENT_ID` | Free |
| Apple | **Services ID** (such as `online.passmark.signin`) | `APPLE_SERVICES_ID` | Apple Developer Program, $99 a year |

A value saved on the page wins over `.env`. An empty box uses `.env`. No client secret or private key
is needed. Apple's private key is only for server-to-server extras such as revoking access; that is
not built. Never store that key in the database.

## Set up Google
1. [Google Cloud Console](https://console.cloud.google.com/apis/credentials) → create an OAuth client
   ID, type **Web application**.
2. **Authorized JavaScript origins**: `https://passmark.online` (plus any other address you serve from).
3. Publish the consent screen.
4. Paste the Client ID, save, press **Check setup**, then try the button.

## Set up Apple
You do not need an Apple device to use the web button. (Whether Apple asks for one when you enrol was
not confirmed.)
1. Join the [Apple Developer Program](https://developer.apple.com/programs/).
2. Certificates, Identifiers & Profiles → create an **App ID** with *Sign in with Apple* on.
3. Create a **Services ID**, turn on *Sign in with Apple*, and configure it. Domain: `passmark.online`.
   Return URL: `https://passmark.online/login/` (the page shows the exact value).
4. Paste the Services ID, save, press **Check setup**, then try the button.
5. *Sign in with Apple for Email Communication*: register the domain you send email from, with SPF or
   DKIM. Without it, emails to people who chose **Hide My Email** (`@privaterelay.appleid.com`) bounce.

Apple refuses localhost and IP addresses, so its button is hidden there and on local network names.

"Check setup" confirms the switch, the ID, the public address and that the server can reach the
provider's keys. Only a real sign-in shows whether the provider accepts the ID.

## Rules (`apps/accounts/social_auth.py`, `social_views.py`)
- **Token checks:** RS256 signature against the provider's keys, issuer, audience, expiry, and a nonce.
  The nonce is ours, works once, lasts 30 minutes and is tied to the browser by an HttpOnly cookie.
- **Finding the person:** by the provider's permanent ID (`SocialIdentity`), never by email once linked.
- **Matching email:** never links by itself. The owner enters their PassMark password once.
  - No password on the account: sign in the usual way and connect from the profile.
  - Two-step sign-in on: the same, so a password alone cannot add a way in.
- **Unverified email:** cannot register or match an account.
- **New people:** a student or parent account without a password. Teachers and institutions use the form.
- **Unchanged:** two-step sign-in, session limits, lockout after five wrong passwords, PIN accounts.
- **Disconnecting** the only way to sign in is refused until a password is set.
- Links are erased with the account and included in the data export.

The sign-in window needs `Cross-Origin-Opener-Policy: same-origin-allow-popups`; only the three pages
above send it (`SOCIAL_POPUP_PATHS` in `apps/core/middleware.py`).
They also send `Referrer-Policy: strict-origin-when-cross-origin`. With `same-origin`, Google cannot see
the site's address and answers "The given origin is not allowed for the given client ID".

Links made before 2026-12-23 were stored in `User.metadata['google_sub']`; migration `0031` copies them.
