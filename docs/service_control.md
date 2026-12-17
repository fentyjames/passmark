# Starting ClamAV, Jitsi and MediaMTX from the app

On a machine that runs PassMark **directly on Windows next to Docker Desktop**
(`deploy/serve-lan-https.ps1`), three helper programs run in Docker:

| Service | What stops working when it is down | How it is started |
|---|---|---|
| ClamAV | every upload is refused ("the scanner isn't responding") | container `passmark-clamav`, created on first start |
| Jitsi | meetings ("Not reachable from this device") | `docker compose up -d` in `docker-jitsi-meet/` |
| MediaMTX | live streams ("Not reachable from this device") | container `passmark-mediamtx` (must already exist) |

If Docker Desktop isn't running, all three are down at once, while the app itself
keeps working.

There are two ways to bring them up.

## 1. Automatically with the server

`deploy/serve-lan-https.ps1` now runs `manage.py services start` before it starts
daphne. That starts Docker Desktop if needed, waits for it (up to about 2½ minutes),
then starts each service and waits (up to `-ClamavWaitSeconds`, default 600) for ClamAV
to load its definitions, so uploads are scanned from the first request. A service that
can't start only prints a warning, and the app still starts (uploads are refused, not
let through, until ClamAV answers: scanning fails closed). If its port is held by an
older PassMark `runserver` or daphne **from this folder**, the script stops it first;
anything else on the port (another project's server included) stops the script. Skip
the services, e.g. when another project's ClamAV already answers on `127.0.0.1:3310`:

```powershell
.\deploy\serve-lan-https.ps1 -NoServices
```

### Ports: PassMark keeps to its own

PassMark serves HTTPS on **its own port, 8447 by default** (`-Port` to change it).
On a PC shared with another server (the old afrilumen one owns 80, 443 and 8001,
and Jitsi 8443), those ports are reserved: the script refuses them even when they
happen to be free, so the other server always gets them whichever starts first.

```powershell
.\deploy\serve-lan-https.ps1 -Hardened -NoServices      # https://<this-pc>:8447/
.\deploy\serve-lan-https.ps1 -Hardened -Port 8450       # another free port
```

`-Hardened` uses `config.settings.lan_https`: DEBUG off, every cookie Secure, LAN
hosts only, and plain `http://` on the port answered with a 308 redirect to
`https://`. It needs a real `SECRET_KEY` (50+ random characters) in `.env`.

Serving 443/80 and the `passmark.internal` network name is opt-in with
`-StandardPorts` (docs/lan_network.md); without it PassMark never touches 443, 80
or the name server, and never stops another project's processes.

The same command works by hand:

```powershell
venv\Scripts\python.exe manage.py services status
venv\Scripts\python.exe manage.py services start            # all three
venv\Scripts\python.exe manage.py services stop jitsi
venv\Scripts\python.exe manage.py services start --wait 600   # and wait for ClamAV
```

Each run ends with `Upload scanning: on (ClamAV)` or `Upload scanning: OFF (...)`,
read from `scanning.effective_backend()` (the Security-settings switch wins over env).

### Start at sign-in (always HTTPS + ClamAV)

```powershell
.\deploy\install-autostart.ps1 -Hardened -DryRun   # show what would be installed, change nothing
.\deploy\install-autostart.ps1 -Hardened           # register the task and start it now
.\deploy\install-autostart.ps1 -Hardened -Port 8450
.\deploy\install-autostart.ps1 -Uninstall
```

This registers the scheduled task **PassMark HTTPS server**: at sign-in of the current
user (Docker Desktop is per user, so not at boot) it runs `serve-lan-https.ps1 -Port
<port> -LogFile logs\serve-lan-https.log` hidden, and restarts it every minute if daphne
exits. The log rotates at 10 MB.

- **Port:** 8447 unless `-Port` is given; the other server's ports are refused.
- **Services:** if a ClamAV already answers on port 3310 when you install, the task
  runs with `-NoServices` and uses it. Force either way with `-NoServices` /
  `-WithServices`.
- **Network name:** the **PassMark network name** task is only added with
  `-StandardPorts`, and never while another program holds ports 443 and 80.

## 2. Start/Stop buttons in Security settings

`/admin-tools/security/` shows a **Services on this machine** card with each
service's state and a **Start** / **Stop** button. The card only appears when
`.env` has:

```
SERVICE_CONTROL_ENABLED=true
```

Restart the server after changing `.env`.

- **Super admins only.** Every start and stop is written to the hash-chained
  audit log as `SERVICE_START` / `SERVICE_STOP`.
- Stopping asks for confirmation and says what breaks: no uploads (ClamAV),
  meetings disconnected (Jitsi), or live classes stopped (MediaMTX).
- Starting runs in the background. The page checks every few seconds until the
  service answers. ClamAV shows **Starting…** for a few minutes while it loads its
  virus definitions, and the first start also downloads the ClamAV image, which
  needs internet once.
- Errors show as short messages. Docker's own output goes only to the server log
  (`logs/django.log`).

### Why it is off by default

Anyone who can run Docker commands effectively controls the whole machine.
That's why the card has these limits:

- It stays off until `SERVICE_CONTROL_ENABLED=true`, and is **always off inside a
  container**. The docker-compose LAN server (`docker-compose.local.yml`) must
  never be given the Docker socket. Its containers restart by themselves
  (`restart: unless-stopped`).
- The page sends only a service name (`clamav`, `jitsi`, `mediamtx`) and
  `start` / `stop`. The commands, container names, image and folder are fixed on
  the server (`apps/core/service_control.py`, from the settings below). They are
  run as argument lists, never through a shell.

## Settings (env)

| Setting | Default | Meaning |
|---|---|---|
| `SERVICE_CONTROL_ENABLED` | `false` | show the card and allow its buttons |
| `SERVICE_CONTROL_DOCKER_BIN` | `docker` | the docker CLI |
| `SERVICE_CONTROL_DOCKER_DESKTOP` | `C:\Program Files\Docker\Docker\Docker Desktop.exe` | launched when the engine isn't running |
| `SERVICE_CONTROL_CLAMAV_CONTAINER` | `passmark-clamav` | |
| `SERVICE_CONTROL_CLAMAV_IMAGE` | `clamav/clamav:stable` | used only when the container doesn't exist yet |
| `SERVICE_CONTROL_MEDIAMTX_CONTAINER` | `passmark-mediamtx` | |
| `SERVICE_CONTROL_MEDIAMTX_PORT` | `1935` | checked on 127.0.0.1 to tell whether it runs |
| `SERVICE_CONTROL_JITSI_DIR` | `<repo>/docker-jitsi-meet` | folder with Jitsi's `docker-compose.yml` and `.env` |
| `SERVICE_CONTROL_JITSI_PORT` | `8443` | checked on 127.0.0.1 |

The ClamAV container is published on `127.0.0.1:<UPLOAD_SCAN_CLAMD_PORT>` only,
which matches the scanner's default address (`UPLOAD_SCAN_CLAMD_HOST=127.0.0.1`).
Scanning on/off is still the separate switch on the same page (docs/clamav.md).
Starting ClamAV doesn't turn scanning on, and stopping it doesn't turn scanning
off: uploads are refused while it's stopped.

### MediaMTX shows "Not set up on this machine yet"

The buttons only start or stop an existing `passmark-mediamtx` container. They
can't create one, because it needs this machine's TLS certificate and the
playback auth hook. Create it once by hand: `bluenviron/mediamtx:1.9.3` with
`deploy/mediamtx.yml`, RTMP on 1935, HLS published on 8890 with TLS from
`deploy/certs/lan.crt`/`lan.key`, and `--restart unless-stopped`. If one exists on
another machine, `docker inspect passmark-mediamtx` shows its exact settings.

Then set the live-stream addresses in Security settings (for example
`https://192.168.111.4:8890` and `rtmp://192.168.111.4:1935`).

Tests: `tests/test_service_control.py`.
