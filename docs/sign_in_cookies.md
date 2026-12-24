# Browser sign-in: tokens only in HttpOnly cookies

Page scripts never hold a sign-in token. The server keeps the JWT pair in
HttpOnly cookies, so an XSS bug cannot copy a session out of the browser.
Code: `apps/accounts/auth_cookies.py`, `apps/accounts/authentication.py`
(`CookieJWTAuthentication`), `apps/accounts/session_views.py`, and the `Auth`
object in `templates/base.html` / `templates/accounts/auth_base.html`.

## The cookies

| Cookie | Holds | Path | Flags | Lifetime |
|---|---|---|---|---|
| `al_access` | access JWT | `/` | HttpOnly, SameSite=Lax | the token's own expiry |
| `al_refresh` | refresh JWT | `/api/v1/auth/` (refresh + logout only) | HttpOnly, SameSite=Strict | token expiry, capped at the LoginSession's `expires_at` |
| `al_signed_in` | `1` (not a credential) | `/` | readable by JS, SameSite=Lax | same as `al_refresh` |

All three are `Secure` on HTTPS requests, and whenever `SESSION_COOKIE_SECURE`
is on (`config.settings.lan_https`, production), so they are never sent over
plain HTTP there.

## "Remember me" unticked: cookies that end with the browser

The lifetimes above are for a ticked "remember me" (the default). Sign-in and
registration both have the box. When it is unticked, all three cookies **and** Django's
`sessionid` are session cookies (no `Max-Age`/`Expires`): closing the browser
signs the person out. This is for shared school and cafe computers.

- `sessions.open_session(remember_me=False)` puts `bs: true`
  (`BROWSER_SESSION_CLAIM`) in the refresh token. Rotation and access tokens copy
  it, so a renewal never turns these back into lasting cookies.
- The LoginSession still ends after 12 hours at most (sooner if the idle timeout
  is shorter). This is the backstop for browsers set to "continue where you left
  off", which can restore session cookies.
- Any new caller of `bind_django_session` must pass
  `browser_session=sessions.is_browser_session(token)`.

## What stays in localStorage

`Auth.setUser()` stores a short profile under `user` for the shell's first paint:
id, name, role, photo, school. `templates/partials/user_cache.html` holds the list
and must never gain contact details, birth date, address or ID numbers; pages that
need more call `Auth.me()`. No code can run while a browser closes, so every page
shell includes that partial: with no `al_signed_in` cookie, the next page opened
removes the profile. New standalone pages (own `<html>`) must include it too.

## Who sets and clears them

- **Set** (`set_auth_cookies`) by every view that issues tokens: password sign-in
  and MFA verify (`mfa_views.py`), Google/Apple sign-in (`social_views.py`),
  registration (`views.RegisterView`) and refresh (`SessionTokenRefreshView`).
- **Refresh** (`POST /api/v1/auth/refresh/`) takes the token from the body, or
  from `al_refresh` when the body has none, and answers with new cookies. A
  failed refresh leaves the cookies alone: another tab may have just rotated
  them, and clearing would sign that tab out.
- **Logout** (`POST /api/v1/auth/logout/`) blacklists the refresh token (body or
  cookie), ends the Django session and clears all three cookies. A browser whose
  token has already expired is still signed out; an API client that sends a bad
  token in the body still gets the error.
- `JWTCookieAuthenticationMiddleware` clears them when the token's LoginSession
  has ended.

## How the API reads them

`DEFAULT_AUTHENTICATION_CLASSES`: `SessionJWTAuthentication` (the
`Authorization: Bearer` header, for API clients), then `CookieJWTAuthentication`
(`al_access`), then `MFASessionAuthentication`.

`CookieJWTAuthentication`:
- is only consulted when there is no `Authorization` header;
- applies the same LoginSession checks as the Bearer path (`sid` active, PIN gate);
- **enforces CSRF** on unsafe methods, because a cookie is sent automatically;
- treats a missing, expired or revoked cookie as anonymous instead of failing,
  so public endpoints keep working; protected ones answer 401.

## Front end rules

- Call the API with `Auth.apiFetch(...)` (or `AlUpload.send` for files). It sends
  the cookies (`credentials: 'same-origin'`) and the `X-CSRFToken` header; on a 401
  it refreshes the cookies once and retries, and signs out only if the retry is
  still 401.
- Never store a JWT in `localStorage`/`sessionStorage`, never write `al_access`
  from JS, and never add an `Authorization` header in page code.
  `Auth.getToken()` / `Auth.getRefresh()` return `null`; they remain only so older
  callers fall through to the cookies. `tests/test_session_client.py` enforces this.
- `Auth.isLoggedIn()` reads the `al_signed_in` hint. `Auth.userId()` comes from the
  cached `/users/me/` profile.
- `Auth.logout()` calls the server (which clears the HttpOnly cookies) and must be
  awaited before navigating to `/login/`: a cookie still set when that page loads
  would sign the browser straight back in.
- Sign-ins made before this change are moved once: on the first app page, a
  `refresh_token` left in `localStorage` is traded for cookies (`Auth.ready`,
  which `apiFetch` awaits), then both stored tokens are deleted. Nobody is
  signed out by the upgrade.

## API clients

For mobile apps and scripts, JSON responses still carry `access` and `refresh`, and
the `Authorization: Bearer <access>` header still works. Our own pages get
`{"signed_in": true}` instead (`auth_cookies.token_body`): the server recognises them
by `Sec-Fetch-Site: same-origin`, or by the refresh token coming from the cookie.
Swagger at `/api/docs/` counts as our own page: sign in on the site first, and it
uses the cookies. Those clients don't get CSRF checks (the header isn't sent automatically).

## Tests

`tests/test_auth_cookies.py` (flags, Secure over HTTPS, cookie-only API access,
CSRF, refresh, logout, stale cookies on public endpoints, session cookies when
"remember me" is unticked) and
`tests/test_session_client.py` (no page stores or writes tokens).
