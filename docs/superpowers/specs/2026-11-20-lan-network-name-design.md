# One fixed name on the community network — design

Date: 2026-11-20. Status: draft, waiting for owner approval.

## Why

PassMark is moving from "this PC broadcasts the Wi-Fi" to a community or city network: one
PassMark server, a main router, and many access points. On 2026-11-20 meetings broke because the
server's address changed from 192.168.111.8 to .3 and four settings still named the old one.

The owner wants, in their words:

- students install the certificate once and never again;
- the system always uses the server's current address on its own;
- joining the Wi-Fi opens the PassMark home page by itself;
- an installed app, a QR code and a typed address keep opening PassMark.

None of the last three can depend on a number. An installed app, a printed QR code or a remembered
address can't update itself. Everything therefore moves to one name, `passmark.internal`, which
the network always resolves to the server's current address.

## Goals

- `https://passmark.internal/` (port 443) opens PassMark from any device on the network. It is
  the address in QR codes, the installed app and printed material.
- Joining the Wi-Fi shows the PassMark welcome page in the phone's or laptop's "sign in to
  network" window. That page works before the certificate is installed.
- A change of the server's address needs no human action. The name keeps working, Jitsi follows,
  and the certificate stays valid.
- The root certificate (`lan-root-ca.crt`, valid to 2036) never changes, so devices install it
  once.
- A super admin can see and change these settings in the app and has a diagnostics page.
- If the server is off, the Wi-Fi itself keeps working: the router still hands out addresses.

## Non-goals

- PassMark does **not** hand out addresses. The main router keeps DHCP (option B, chosen by the
  owner).
- No configuring routers or access points from the app. Vendor APIs differ, and it would mean the
  server holding router passwords.
- No IPv6 name answers in this slice (A records only; AAAA queries get an empty answer).
- No Linux `dnsmasq` path changes. `deploy/dnsmasq.conf` stays for Ubuntu hosts.

## Anti-goals (would count as failure even if it works)

- Any step that makes students reinstall the certificate.
- Logging which websites people look up. Only counts per device are kept, never names queried.
- A server address, port or command taken from a browser request (CLAUDE.md SSRF and
  service-control rules).
- Editing `.env` files from the app.

## Approaches considered

- **A. PassMark runs DHCP and DNS for the whole network.** Works with any brand, but if the
  server is off nobody gets on the Wi-Fi at all. Rejected.
- **B. The router keeps DHCP, and PassMark answers name lookups. Chosen by the owner.**
  One-time router setup: DNS server = PassMark, plus an address reservation for the server.
  Access points run in bridge mode.
- **C. A fixed name with no pop-up.** Doesn't meet the "opens by itself" goal. Rejected.

## The owner's decisions

| Part | Decision |
|---|---|
| Addresses (DHCP) | Main router |
| Name lookups (DNS) | PassMark's own DNS responder |
| Other names | Forwarded to internet DNS when there is internet |
| Server address | Reserved on the router (watcher still copes if it changes) |
| Access points | Bridge mode |
| Welcome page | Captive-portal pop-up |
| Main address | `https://passmark.internal` |
| Certificate | Existing private root CA, unchanged |
| Jitsi | Follows the server's address automatically |
| Monitoring | Security settings card + network diagnostics page |
| Failure | Wi-Fi stays up when the server is off |

The diagnostics page should show: connected devices, their addresses, DNS status, access-point
status, Jitsi availability and certificate validity (owner request).

## Design

### 1. Serving on the name

- `daphne_dual.py` also listens on **443** and **80**, besides 8001. They use the same dual
  HTTP/HTTPS endpoint, so the real client IP stays on the socket (no TCP proxy, see CLAUDE.md
  "Running server on :8001").
- `serve-lan-https.ps1` gets `-Ports 8001,443,80`. That is the default when the network mode is
  on, and it falls back to 8001 alone if 443 or 80 is taken, with a warning.
- `deploy/firewall-lan.ps1` gets inbound rules for TCP 80/443 and UDP/TCP 53. They need admin
  rights once.
- Settings: `ALLOWED_HOSTS` and `CSRF_TRUSTED_ORIGINS` always include `passmark.internal`
  (with and without a port). The hard-coded `192.168.111.8` in `development.py` goes; at startup
  the settings add this machine's current private IPs (`_lan_ipv4s()` moves to a small module both
  can import). In `lan_sqlite` the captive-check hosts are handled before host validation (see 3).
- `NetworkStatusView.phone_url` and its QR code become `https://passmark.internal/` whenever
  the network name is on. A typed IP still works, but it is no longer what PassMark advertises.

### 2. DNS responder (`deploy/lan_dns.py`, started by the serve script)

- A pure-Python UDP+TCP responder on port 53. It binds the server's LAN address, not 0.0.0.0, so
  it doesn't collide with Windows Mobile Hotspot's DNS proxy on 192.168.137.1. It uses `dnslib`
  (new pinned dependency, pure Python).
- Answers:
  - `passmark.internal` and `passmark.local` (A) → the server's current address, re-read every
    10 s, TTL 30 s. A record caught mid-change expires quickly.
  - The OS connectivity-check names (list below) → the server's address, but only when the
    welcome pop-up setting is on.
  - Everything else is forwarded to `LAN_DNS_UPSTREAM` (env only; default `1.1.1.1,8.8.8.8`)
    with a 2 s timeout. If no upstream answers, it returns SERVFAIL, so phones see "no internet"
    and show the sign-in window.
- Connectivity-check names: `connectivitycheck.gstatic.com`, `clients3.google.com`,
  `connectivitycheck.android.com`, `captive.apple.com`, `www.apple.com` (only its
  `/library/test/success.html` path matters), `www.msftconnecttest.com`, `www.msftncsi.com`,
  `detectportal.firefox.com`, `nmcheck.gnome.org`. The list lives in one module so the DNS and
  the Django side share it.
- Every 30 s the responder writes a status file, `deploy/state/lan_dns.json` (gitignored). It
  holds: running, bound address, upstream reachable, and per-client counts (client IP, first seen,
  last seen, number of queries in the last 15 min). It records **no names queried**.
- It reads the `network` settings (section 5) from the database through Django every 10 s,
  cached, so a change on the settings page takes effect without a restart.

### 3. Welcome pop-up (`CaptivePortalMiddleware` + `/welcome/`)

- The middleware is first in `MIDDLEWARE`, so it runs before host validation. When the raw `Host`
  is a connectivity-check name:
  - If the client IP has not "continued" yet, it answers `302 → http://passmark.internal/welcome/`.
  - If it has, it gives the "online" answer that host expects (204 for Google/Android, the
    Success page for Apple, the NCSI text for Microsoft). That way phones stop asking and keep the
    Wi-Fi.
- "Continued" is a per-client-IP flag in the cache, set by the Continue button on `/welcome/`.
  It lasts `welcome_grace_hours` (default 12). Without this, iPhones keep the sign-in sheet open,
  and closing it offers to leave the network.
- `/welcome/` is a public page served over plain HTTP (no shell, no JS required):
  - the PassMark name and logo;
  - "Install the school certificate" (`/install-cert/`, existing), shown first when this device
    hasn't installed it yet. A failed HTTPS image probe tells us, as `al-cert.js` already does.
  - "Open PassMark" → `https://passmark.internal/` (opens in the real browser: Continue first
    sets the flag, then the link targets `_blank`).
  - "Install the app" hint.
- With the setting off, the middleware does nothing and DNS forwards the check names normally. The
  network then behaves like ordinary Wi-Fi.

### 4. Address watcher (`manage.py lan_address watch`, started by the serve script)

Every 15 s it finds the primary private IPv4 (or uses the fixed address from settings). On a
change it does five things:

1. **Jitsi.** It writes `deploy/state/jitsi-lan.env` with `PUBLIC_URL=https://passmark.internal:8443`
   and `JVB_ADVERTISE_IPS=<address>`. `service_control` passes it as a second
   `--env-file` after `.env` (later wins), so `docker-jitsi-meet/.env` is never edited. Then it
   runs `compose up -d` (argv, existing path) so `web` and `jvb` pick it up.
2. **Meetings default.** `runtime_config.meetings()` defaults `jitsi_domain` to
   `passmark.internal:8443` when the network name is on. A super admin's own override still wins.
3. **Certificate.** If the new address isn't in `lan.crt`, it re-issues the leaf with
   `make_lan_cert.py` (root CA reused, so no device reinstalls), adding the address. It copies the
   cert and key to Jitsi as today. The name is always in the cert, so this only matters for
   people typing the number.
4. **App host list.** It restarts daphne, which the serve script already restarts on exit, so the
   settings pick up the new address.
5. **Record.** It writes an audit row `LAN_ADDRESS_CHANGE` (old → new) via `record_admin_action`
   with no actor, and updates `deploy/state/lan_address.json`.

The DNS responder picks up the new address by itself through its 10 s re-read.

### 5. Settings (`runtime_config` section `network`, key `security.network`)

These live on the Security settings page, super admin only, changed through `set_overrides()`
(validated and audited):

| Field | Default | Notes |
|---|---|---|
| `enabled` | off until first set up | turns on the name, ports 80/443, DNS responder and watcher |
| `name` | `passmark.internal` | read-only in this slice (it must be in the certificate) |
| `address_mode` | `auto` | `auto` or `fixed` |
| `fixed_address` | — | must be one of this machine's own private addresses (checked against `_lan_ipv4s()`), so it can't point anywhere else |
| `welcome_popup` | on | see the trade-off below |
| `welcome_grace_hours` | 12 | 1–72 |

The upstream DNS stays env-only (`LAN_DNS_UPSTREAM`), because the server connects to it.

**Welcome pop-up trade-off.** When the network shares internet, the pop-up only appears because
PassMark answers the phones' internet checks itself. After Continue, the phone gets the real
"online" answer, so there's no lasting harm. Between joining and Continue, some Android phones may
use mobile data instead. The page explains this next to the switch.

### 6. Network diagnostics (`/admin-tools/network/`, super admin)

A new page with a sidebar entry under Security & system. It reads
`GET /api/v1/security/network/diagnostics/`.

- **Server address:** current address, auto or fixed, last change (from `lan_address.json`).
- **Name:** `passmark.internal` resolves to the current address. The server asks its own
  responder.
- **DNS responder:** running, bound address, upstream internet reachable, queries in the last
  15 min.
- **Welcome pop-up:** on or off, and devices that continued in the last 12 h.
- **Devices on the network:** devices PassMark has seen in the last 15 min (from DNS clients),
  with address, first and last seen, and query count. Where a signed-in session comes from that
  address, it also shows who is signed in (`LoginSession`, scoped like `session_admin`).
  - *My call:* the router's own DHCP lease table isn't readable without vendor-specific router
    access (non-goal), so "connected devices" means devices that used the network's name lookups.
    That is every phone or laptop that got PassMark as its DNS server.
- **Access points:** reachable or not, with response time, for each access point listed in
  `LAN_ACCESS_POINTS` (env only: `name=ip,…`). It probes with `ping` via argv. There's no
  address entry in the UI, to honour the SSRF rule.
- **Jitsi:** HTTPS answers on 8443; served `config.js` websocket host = the name; JVB advertises
  the current address; meetings JWT configured.
- **Certificate:** leaf expiry, leaf covers the name and the current address, leaf matches
  `lan.key`, Jitsi has the same leaf, root CA expiry.
- **Router setup card:** printable steps for the main router ("DNS server = <address>, reserve
  <address> for this server's MAC <mac>") and for access points (bridge mode, DHCP off).

Each check has `ok / warn / bad` with a plain-language fix, like the existing "Phones & network"
card, which links to this page.

### 7. Docs and tests

- `docs/lan_network.md`: router setup, access points, what to expect on Android, iPhone and
  Windows, and the failure behaviour.
- New §0 entry in CLAUDE.md.
- Tests:
  - DNS answer logic (unit, no socket bind);
  - middleware redirect and grace;
  - the `network` settings validation, including that `fixed_address` must be local;
  - watcher change handling, with `service_control` and `make_lan_cert` mocked;
  - diagnostics permissions (super admin only) and the no-query-names rule;
  - QR code uses the name.

## Failure behaviour

- **Server off:** phones still join the Wi-Fi and get addresses from the router. Name lookups
  fail, though, including internet ones, because PassMark is the network's only DNS server.
  - Adding a public secondary DNS on the router would keep internet names working, but phones
    would then sometimes fail to find `passmark.internal`. The docs recommend PassMark as the
    only DNS server and say so plainly.
- **Address changes despite the reservation:** the watcher handles it (section 4). The router
  keeps sending phones to the old DNS address until they renew their lease, which is why the
  reservation matters.
- **Port 80/443 or 53 taken:** the serve script warns, and the diagnostics page shows it as `bad`.

## Things the owner should know

- **Apps installed from a number address** (e.g. `https://192.168.111.3:8001`) belong to that
  address. Each device opens `https://passmark.internal` once and reinstalls the app from there.
  The certificate is **not** reinstalled.
- **Today's Windows Mobile Hotspot** forces its own DNS on 192.168.137.1, so the pop-up can't be
  tested on it. The name and watcher can be tested on it; the pop-up needs the router.

## Order of work

1. Name, ports 80/443, settings host lists, watcher, Jitsi env file, QR uses the name.
2. DNS responder.
3. Welcome pop-up middleware and `/welcome/`.
4. Settings card, diagnostics page and API.
5. Docs, CLAUDE.md, i18n catalogs.

## Left to the builder

Module layout, the exact `dnslib` version, the status-file format, probe timeouts, and page
layout within the design system.
