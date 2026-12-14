# Self-hosted Jitsi Meet (JWT-protected) for PassMark Meetings

> **Switching networks?** The running deployment uses the live
> `../../docker-jitsi-meet/` clone, and the node is moved between LAN / Tailscale /
> Cloudflare doorways with **one command**: `..\set-mode.ps1 <lan|tailscale|cloudflare>`.
> See **[../modes/README.md](../modes/README.md)**. This folder remains the
> conceptual reference for how JWT auth is wired; the mode switcher is the
> day-to-day operational tool.

The `/conference/` feature embeds Jitsi via `JitsiMeetExternalAPI`. By default it
points at the public `meet.jit.si` and joins rooms anonymously. For a real
deployment — especially the offline / on-prem target — run your own Jitsi and
turn on **JWT room protection** so only authenticated PassMark users can enter,
and only hosts/teachers get moderator rights.

This folder is a trimmed copy of the official
[`jitsi/docker-jitsi-meet`](https://github.com/jitsi/docker-jitsi-meet) stack
with JWT auth wired to match Django's settings.

## How the pieces fit

```
Browser ──(1) GET /api/v1/meetings/<slug>/token/──► Django  ── signs JWT (HS256, JITSI_APP_SECRET)
   │                                                            claims: room, exp, context.user.moderator
   └──(2) JitsiMeetExternalAPI(domain, { jwt })──► Jitsi web ──► Prosody validates JWT
                                                                  (JWT_APP_SECRET must match)
```

- Django signs the token in `apps/meetings/jwt_utils.py`.
- The endpoint is `MeetingViewSet.token` (`/api/v1/meetings/<slug>/token/`).
- The frontend fetches it in `templates/conference/index.html → join()` and passes
  it as the `jwt` option **only when** `/api/v1/meetings/config/` reports
  `jwt_enabled: true`.
- Moderator = the meeting `host`, the linked course's `instructor`, or any
  `teacher`+ role.

## 1. Configure

```bash
cd deploy/jitsi
cp .env.example .env
# Generate the internal component passwords and paste them into .env:
docker run --rm jitsi/base:stable /usr/bin/gen-passwords.sh
# Set a strong JWT secret:
#   JWT_APP_SECRET=<long random string>
```

Also export `DOCKER_HOST_ADDRESS=<host LAN/public IP>` so the JVB advertises a
reachable media address (required when clients aren't on the Docker host).

## 2. Run

```bash
docker compose up -d
```

Jitsi is now at `https://<your-host>:8443` (per `PUBLIC_URL` / `HTTPS_PORT`).

## 3. Point Django at it

Set these (e.g. in the project `.env`) so they **match** the Jitsi `.env`:

```env
JITSI_DOMAIN=meet.passmark.local      # your Jitsi PUBLIC_URL host (no scheme)
JITSI_APP_ID=passmark                 # == JWT_APP_ID
JITSI_APP_SECRET=<same as JWT_APP_SECRET>
JITSI_JWT_ENABLED=true                 # auto-true when JITSI_APP_SECRET is set
JITSI_JWT_TTL_SECONDS=14400            # token lifetime (default 4h)
JITSI_JWT_ISSUER=passmark             # == JWT_ACCEPTED_ISSUERS
JITSI_JWT_AUDIENCE=passmark           # == JWT_ACCEPTED_AUDIENCES
JITSI_JWT_SUB=meet.passmark.local     # tenant/domain (defaults to JITSI_DOMAIN)
```

Then validate the wiring before starting:

```bash
python manage.py check
```

### Only hosts and teachers are moderators

The token PassMark signs says `moderator: true` only for the meeting host, the
course teacher and admins. Jitsi ignores that unless the Jitsi `.env` has:

```env
XMPP_MUC_MODULES=token_affiliation   # owner/member from the token's moderator claim
ENABLE_AUTO_OWNER=false              # don't make the first person in a room owner
JICOFO_ENABLE_AUTH=0                 # prosody checks the token; jicofo must not, or
                                     # it makes every authenticated person OWNER
```

Then `docker compose up -d` (a plain `restart` does not re-read `.env`). Check:
jicofo's log shows `Member joined … role=OWNER` for the teacher and
`role=PARTICIPANT` for students; opening the room URL without a token still
shows "Authentication required". `mod_token_affiliation` ships in the
`jitsi/prosody` image (`docker exec <prosody> ls /prosody-plugins`); on an image
without it, drop the jitsi-contrib `token_affiliation` plugin into
`${CONFIG}/prosody/prosody-plugins-custom/`.

Also remember: when the server's LAN address changes, `PUBLIC_URL` and
`JVB_ADVERTISE_IPS` change too (`deploy/set-mode.ps1 lan` rewrites them) and the
containers must be **recreated** with `docker compose up -d`, or browsers keep
connecting to the old address and drop out of the meeting.

`apps/meetings/checks.py` will **error** if JWT is on but the secret is empty,
and **warn** if the secret is weak or `JITSI_DOMAIN` is still meet.jit.si — the
usual causes of an unexpected "please log in" prompt.

Restart Django. Now `/conference/` issues per-user tokens: because you are the
host / course instructor / teacher+, you arrive as **moderator** and the meeting
starts immediately — **no second login**. The public anonymous flow is disabled
server-side.

> **Recording** (the toolbar `recording` button) additionally needs a **Jibri**
> container + the `jibri` profile from the upstream stack; it's omitted here to
> keep the core small. Add it from `docker-jitsi-meet` when you need it.

## Notes & caveats

- Pin image tags (`jitsi/web:stable-XXXX`) in production rather than `:stable`.
- TLS: terminate at `web` (Let's Encrypt env vars) or front it with your existing
  reverse proxy.
- Open **UDP `JVB_PORT`** (default 10000) on the firewall or media won't flow.
- If clients can reach Jitsi but instantly get kicked, the JWT secret/issuer/
  audience don't match between Django and Jitsi — these three must be identical.
