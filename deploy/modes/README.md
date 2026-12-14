# PassMark Edge Node — three doorways, one switch

One node (this machine: Django + Jitsi + Postgres + Ollama). It never changes.
What changes is the **doorway** people reach it through. Each doorway dictates the
hostname, the TLS cert, and what a device needs — and those must stay in sync
across **two** env files. `set-mode.ps1` keeps them in sync for you.

```
                        PassMark Edge Node
                               │   set-mode <x>
        ┌──────────────────────┼──────────────────────┐
        │                      │                      │
   Tailscale              Cloudflare              LAN Wi-Fi
   (dev mode)             (demo mode)             (school mode)
   mesh VPN               public tunnel           offline LAN
   real cert              trusted cert            self-signed
   reach anywhere         no installs             trust-once
```

## Usage

```powershell
.\deploy\set-mode.ps1 lan          # classroom / offline
.\deploy\set-mode.ps1 tailscale    # test from any device, anywhere
.\deploy\set-mode.ps1 cloudflare   # public stakeholder demo
```

Each run:
1. Rewrites `E:\passmark\.env` (`JITSI_DOMAIN`, `ALLOWED_HOSTS`, `PASSMARK_MODE`).
2. Rewrites `docker-jitsi-meet\.env` (`PUBLIC_URL`, `JVB_ADVERTISE_IPS`, `HTTPS_PORT`).
3. Installs the right TLS cert for the mode.
4. Restarts the Jitsi `web` + `jvb` containers.
5. Prints the one remaining step: **restart Django** (`python manage.py runserver 0.0.0.0:8001`).

Constants it never touches: `JITSI_APP_SECRET`, `JITSI_JWT_ISSUER`, `JITSI_JWT_AUDIENCE`,
and `JITSI_JWT_SUB=meet.jitsi` (the XMPP domain — same in every mode).

Flags: `-RegenCert` (force self-signed regen), `-NoRestart` (apply env only).

---

## 🔵 LAN Wi-Fi — school mode

Fully offline. `AF_LAN_IP=auto` re-detects the node's IPv4 each switch, so a new
DHCP lease doesn't break anything. The self-signed CA is exported to
`docker-jitsi-meet\passmark-jitsi-lan.crt` for device trust.

**Per device (once):** join the same Wi-Fi, copy that `.crt` over, trust it:
- **Android:** Settings → Security → Encryption & credentials → Install a certificate → CA certificate.
- **iPhone/iPad:** open the `.crt` → install profile → Settings → General → About → Certificate Trust Settings → enable.
- **Windows/Mac:** double-click → Trusted Root / Keychain "Always Trust".

Then browse to `http://<node-ip>:8001`.

## 🟢 Tailscale — dev mode

Mesh VPN; reach the node from anywhere, no port-forwarding. With **HTTPS
Certificates** enabled in the tailnet admin console (DNS → HTTPS), `set-mode
tailscale` mints a **real Let's Encrypt cert** for the MagicDNS name — so there
is **no per-device cert trust at all**. Devices just need the Tailscale app and
membership in your tailnet, then browse to `http://<magicdns-name>:8001`.

Set `AF_TS_REAL_CERT=0` in `tailscale.env` to keep the self-signed cert instead.

## 🟡 Cloudflare — demo mode

Public demo via an outbound-only Cloudflare Tunnel. Visitors open the URL in any
browser — Cloudflare presents a trusted cert, nothing to install.

One-time setup: edit `cloudflare.env` (your hostnames + tunnel name), then
`deploy/cloudflared/config.example.yml`, then:
```
cloudflared tunnel login
cloudflared tunnel create passmark
cloudflared tunnel route dns passmark meet.passmark.online
cloudflared tunnel route dns passmark app.passmark.online
cloudflared tunnel run passmark
```

⚠️ Cloudflare carries signalling, **not** JVB media (UDP 10000). Demos fall back
to TCP/443 via TURN — fine for a few participants, not a full class. Use LAN or
Tailscale for real classroom load.

---

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Click *Join* → nothing happens | JWT rejected by prosody | Confirm `JITSI_JWT_SUB=meet.jitsi` (not the public host). If still rejected, try `*`. |
| "Could not load the video service" | cert not trusted / wrong host | Re-trust the cert; confirm `JITSI_DOMAIN` matches the URL you typed. |
| Works on server, not on phone | firewall / cert | Open TCP 8443/8001 + UDP 10000; install the CA on the device. |
| Joins then instantly kicked | secret/iss/aud mismatch | These three must be identical in both `.env` files. |
| No video between devices, audio ok | JVB advertising wrong IP | `JVB_ADVERTISE_IPS` must be an IP the clients can reach. |

Firewall (run once, **elevated** PowerShell):
```powershell
New-NetFirewallRule -DisplayName "PassMark Jitsi 8443" -Direction Inbound -Protocol TCP -LocalPort 8443 -Action Allow
New-NetFirewallRule -DisplayName "PassMark Django 8001" -Direction Inbound -Protocol TCP -LocalPort 8001 -Action Allow
New-NetFirewallRule -DisplayName "PassMark JVB media"  -Direction Inbound -Protocol UDP -LocalPort 10000 -Action Allow
```
