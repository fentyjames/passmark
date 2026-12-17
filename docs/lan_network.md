# One name for the whole community network

Every phone, laptop and tablet on the PassMark Wi-Fi reaches the server at
**`https://passmark.internal`**, whatever address the server has. QR codes,
installed apps, bookmarks and typed addresses all use that name. Joining the
Wi-Fi opens the PassMark welcome page by itself.

Design: `docs/superpowers/specs/2026-11-20-lan-network-name-design.md`.

## How it works

| Part | Who does it |
|---|---|
| Hands out addresses (DHCP) | The main router |
| Answers `passmark.internal` (DNS) | PassMark (`manage.py lan_dns serve`) |
| Other names (internet) | PassMark forwards them to `LAN_DNS_UPSTREAM` |
| Welcome pop-up | PassMark answers the phones' internet checks (`apps/core/captive.py`) |
| Server address changes | `manage.py lan_address watch` updates Jitsi and the certificate |
| Health | **Admin → Security & system → Network** (`/admin-tools/network/`) |

`deploy/serve-lan-https.ps1 -StandardPorts` starts the DNS responder and the
watcher, and serves ports 443 and 80 as well as its own port (8447 by default),
once **Use passmark.internal on this network** is switched on (Network page).
Without `-StandardPorts` PassMark serves only its own port. When another program
already holds both 443 and 80 (e.g. the afrilumen server on the same PC), the
network name is left to it either way (docs/service_control.md).

## One-time setup

1. **Firewall** (Administrator PowerShell): `.\deploy\firewall-lan.ps1`. It opens TCP 443,
   TCP 80 and DNS on 53 (UDP and TCP), besides the existing ports.
2. **Main router:**
   - Set the **DNS server** it hands out to this server's address, and only that one.
     The Network page prints the exact address.
   - Reserve that address for this server's network card (DHCP reservation). The Network
     page prints the card's MAC address.
3. **Every other router or access point:** switch it to **access point / bridge mode**
   with its DHCP turned off. Then there is one network and one DHCP server.
4. **Network page:** switch on **Use passmark.internal on this network**, then restart
   the serve script.
5. Optional: list the access points in the server's `.env` so the Network page can check
   them:

   ```
   LAN_ACCESS_POINTS=library=192.168.111.20,hall=192.168.111.21
   ```

**Server-only settings (`.env`, never from the browser):**
- `LAN_DNS_UPSTREAM`: the internet DNS servers, default `1.1.1.1,8.8.8.8`. Never set the
  router or this server; those are dropped to avoid a loop.
- `LAN_DNS_PORT`: default 53.
- `LAN_JITSI_CERT_DIR`: default `CONFIG=` in `docker-jitsi-meet/.env` + `/web/keys`.

## What people see

- **Android:** a "Sign in to Wi-Fi network" notice opens the welcome page.
- **iPhone / iPad:** a sheet opens the welcome page by itself.
- **Windows:** the browser opens the welcome page, or a "Sign in" notice appears.
- **The welcome page** offers:
  1. **Install the school certificate** — once per device, never again. The root
     certificate is kept for its whole life (until 2036).
  2. **Open PassMark** — after that the device gets the normal "online" answer for
     12 hours (adjustable).
  3. A hint to install the app.

## The welcome pop-up and shared internet

The pop-up appears because PassMark answers the phones' internet check. When
the network also shares internet, phones get the real "online" answer only
after tapping **Open PassMark**. Before that, some Android phones may use
mobile data. Turn **Show the welcome pop-up** off if internet is shared and
nobody needs the pop-up.

## When the server is off

The Wi-Fi keeps working and devices still get addresses from the router. But
name lookups fail, internet ones included, because PassMark is the network's
only DNS server. Adding a public "secondary DNS" on the router would keep
internet names working, but phones would then sometimes fail to find
`passmark.internal`, so this is not recommended.

## Routers that only set their own DNS

Some routers (the Air 4960R mesh, for one) only let you choose the DNS server the
**router itself** uses, not the one it hands to devices. That works too: tick
"Use Static DNS IPv4 Addresses", enter this server's address only, and leave IPv6
alone. Devices ask the router, the router asks PassMark. The Network page then
counts one device (the router) instead of each phone.

## Starting at sign-in

`deploy\install-autostart.ps1` (no Administrator needed) adds the scheduled task
**PassMark HTTPS server**: it runs the serve script hidden at sign-in and
restarts it within a minute if it stops; with `-StandardPorts` and the name on it
also adds **PassMark network name** for the name server (see below). Both start at sign-in, not at boot,
because Docker Desktop runs per user: turn on automatic sign-in, or keep
Windows Update from restarting the PC while people need the Wi-Fi. Never let
the server PC sleep (on battery too: `powercfg /change standby-timeout-dc 0`).

## Developing on the server PC

While the name is on, every name lookup on the Wi-Fi goes through this PC.

- **The name server runs in its own task,** "PassMark network name"
  (`deploy\serve-lan-network.ps1`, installed by `install-autostart.ps1` while the
  name is on). Stopping or restarting the app (`PassMark HTTPS server`) doesn't
  touch it; only PassMark's own pages are down meanwhile. **Never stop the network
  task** while the router points here: no website would load for anyone. It
  restarts the name server within a few seconds if it stops.
- **Run your development server on another port:**
  `venv\Scripts\python.exe manage.py runserver 0.0.0.0:8010`, and open
  `http://127.0.0.1:8010`. Leave PassMark's port (8447), and 8001, 80, 443 and 53, to the live servers. (On the
  owner's PC 8000 is taken by WSL and 8002 by another project.) To test from a
  phone, open `http://<this PC's address>:8010` after allowing TCP 8010 in the
  firewall.
- **Same database.** Both use `db.sqlite3`, so a migration or data change in
  development is live at once. Copy the database first if a change is risky.
- **Picking up your changes on the live server.** Daphne doesn't reload by itself.
  Restart it with `Stop-ScheduledTask 'PassMark HTTPS server'; Start-ScheduledTask
  'PassMark HTTPS server'`. PassMark is back in about half a minute; the
  internet keeps working throughout.
- **To take the network off PassMark for a while,** untick "Use Static DNS IPv4
  Addresses" on the router first. Then you can stop both tasks freely.

## When the address changes

Within 15 seconds the watcher:
- writes `deploy/state/jitsi-lan.env` and restarts Jitsi (compose reads it after `.env`);
- re-issues the server certificate if it doesn't name the new address;
- logs `LAN_ADDRESS_CHANGE` in the audit log.

The name keeps working throughout. A re-issued certificate keeps the same root, so no
device reinstalls anything. It reaches the app at its next restart, which only matters to
people typing the number. The router reservation stops this happening at all.

## Known limits

- **Windows Mobile Hotspot** forces its own DNS (192.168.137.1), so the pop-up can't be
  tested on it. Use the router.
- **Apps installed from a number address** (e.g. `https://192.168.111.3:8001`) belong to
  that address. Open `https://passmark.internal` once and install the app again from
  there, then remove the old one; the phone can't merge the two. The certificate is not
  reinstalled. While the name is on, any page opened through a private number address shows
  a notice with that link ("Not now" hides it until the app is closed); loopback and
  Tailscale addresses don't (`context_processors.lan_moved`).
- **"Devices" on the Network page** means devices that used PassMark's name lookups in
  the last 15 minutes. The router's own device list isn't read.
- **What is and isn't stored:** PassMark keeps a count per device and never which
  websites people look up.
