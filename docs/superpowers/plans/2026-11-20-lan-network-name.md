# One Fixed Name on the Community Network — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every device on the community Wi-Fi reaches PassMark at `https://passmark.internal`, gets a welcome pop-up on joining, and keeps working when the server's address changes — with a settings card and a diagnostics page for super admins.

**Architecture:** One shared module (`apps/core/lan_network.py`) owns the name, the current address and the state files. Two host-side management commands run next to daphne: a DNS responder (`lan_dns`) and an address watcher (`lan_address`). Django gets a dynamic host list, a captive-portal middleware with a public `/welcome/` page, a `network` runtime_config section and a diagnostics API/page.

**Tech Stack:** Django 5 / DRF, daphne via `deploy/daphne_dual.py`, `dnslib` (new, pure Python), Docker Compose for Jitsi, PowerShell serve script.

**Spec:** `docs/superpowers/specs/2026-11-20-lan-network-name-design.md`

## Global Constraints

- Branch `feat/lan-network-name` off `main`. Conventional Commits with scope (`feat(network): …`). Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Name: `passmark.internal` (also answer `passmark.local`). Root CA `deploy/certs/lan-root-ca.*` is never regenerated (`make_lan_cert.py` without `--new-ca` only).
- No `.env` file is ever written by code. Jitsi overrides go to `deploy/state/jitsi-lan.env` (gitignored, with `deploy/state/`).
- Addresses the server connects to are env-only: `LAN_DNS_UPSTREAM` (default `1.1.1.1,8.8.8.8`), `LAN_ACCESS_POINTS` (`name=ip,…`, private IPv4 only), `LAN_JITSI_CERT_DIR` (default: `CONFIG=` from `<SERVICE_CONTROL_JITSI_DIR>/.env` + `/web/keys`).
- Subprocesses: argv lists only, never `shell=True`; output to the log, errors leave as codes.
- The DNS responder never stores or logs queried names — only per-client counts.
- Settings change only through `runtime_config.set_overrides()`; section `network`, key `security.network`, super admin only.
- Audit rows only via `record_admin_action` (`LAN_ADDRESS_CHANGE`).
- All user-facing strings translated; in Alpine/`<script>` use `{{ _("…")|escapejs }}`. Run `al_makemessages` + `bootstrap_translations --compile-only` at the end.
- Tests are slow on this machine (~12 s each): run the task's own test file, not the full suite.
- Use `venv/Scripts/python.exe`.

## Review Focus

1. **The server has no private address** (cable out, Wi-Fi off): `current_address()` returns `None`; DNS answers the name with an empty answer (never a stale IP); the watcher does not rewrite Jitsi to an empty address. Tests in Tasks 1, 3, 4.
2. **Two private addresses at once** (PC hotspot `192.168.137.1` plus the router LAN): auto mode picks the primary-route address; a fixed address that disappears falls back to auto and diagnostics warn. Tests in Tasks 1, 6.
3. **Upstream DNS points back at PassMark** (someone sets the router as upstream, and the router forwards to us): upstreams equal to one of this machine's own addresses are dropped, so there is no forwarding loop; with none left, answer SERVFAIL. Test in Task 4.
4. **Names with odd case or a trailing dot** (`PassMark.INTERNAL.`): normalised before matching, in both DNS and the captive middleware `Host` check. Tests in Tasks 4, 5.
5. **Hardened mode** (`-Hardened`, Secure-only cookies, `redirectHttp=1`): port 80 must still serve `/welcome/` and the check hosts over plain HTTP, and "Continue" must work without a CSRF cookie. Tests in Task 5; serve-script endpoint in Task 7.

---

### Task 1: Shared network core and the `network` settings section

**Files:**
- Create: `apps/core/lan_network.py`
- Modify: `apps/core/runtime_config.py` (add section + reader), `apps/core/views.py` (`_lan_ipv4s` becomes an import alias of `lan_network.lan_ipv4s`), `.gitignore` (`deploy/state/`)
- Test: `tests/test_lan_network_core.py`

**Interfaces:**
- Produces:
  - `NAME = 'passmark.internal'`, `NAMES = ('passmark.internal', 'passmark.local')`
  - `CHECK_HOSTS: dict[str, dict[str, tuple[int, str, str]]]` — host → path → `(status, content_type, body)` success answer. Exact entries:
    - `connectivitycheck.gstatic.com`, `clients3.google.com`, `connectivitycheck.android.com`: `/generate_204` → `(204, 'text/plain', '')`
    - `captive.apple.com`: `/hotspot-detect.html` and `/` → `(200, 'text/html', '<HTML><HEAD><TITLE>Success</TITLE></HEAD><BODY>Success</BODY></HTML>')`
    - `www.msftconnecttest.com`: `/connecttest.txt` → `(200, 'text/plain', 'Microsoft Connect Test')`
    - `www.msftncsi.com`: `/ncsi.txt` → `(200, 'text/plain', 'Microsoft NCSI')`
    - `detectportal.firefox.com`: `/success.txt` → `(200, 'text/plain', 'success\n')`
    - `nmcheck.gnome.org`: `/check_network_status.txt` → `(200, 'text/plain', 'NetworkManager is online\n')`
    - (`www.apple.com` is deliberately absent: answering it would break apple.com browsing.)
  - `normalize_host(host: str) -> str` — lower-case, strip a trailing dot and any `:port`.
  - `lan_ipv4s() -> list[str]` — moved verbatim from `apps/core/views.py`.
  - `current_address() -> str | None` — `fixed_address` when `address_mode == 'fixed'` and it is still in `lan_ipv4s()`, else `lan_ipv4s()[0]`, else `None`; cached 10 s (`cache` key `lan:addr`).
  - `STATE_DIR = settings.BASE_DIR / 'deploy' / 'state'`; `read_state(name: str) -> dict` (`{}` if missing/corrupt); `write_state(name: str, data: dict) -> None` (temp file + `os.replace`).
  - `runtime_config.network() -> dict` with fields `enabled` (bool, default False), `name` (read-only choice `passmark.internal`), `address_mode` (`auto`|`fixed`, default `auto`), `fixed_address` (default `''`; validator `_local_address`: must be in `lan_ipv4s()`), `welcome_popup` (bool, default True), `welcome_grace_hours` (int 1–72, default 12).

- [ ] **Step 1: Write the failing tests**

```python
def test_normalize_host():
    assert lan_network.normalize_host('PassMark.INTERNAL.') == 'passmark.internal'
    assert lan_network.normalize_host('captive.apple.com:80') == 'captive.apple.com'

def test_current_address_auto_takes_primary(monkeypatch):
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3', '192.168.137.1'])
    assert lan_network.current_address() == '192.168.111.3'

def test_current_address_none_without_private_ip(monkeypatch):
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: [])
    assert lan_network.current_address() is None

def test_fixed_address_must_be_local(root, monkeypatch):
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3'])
    with pytest.raises(ValidationError):
        runtime_config.set_overrides(root, 'network', {'fixed_address': '10.9.9.9'})

def test_fixed_address_that_vanished_falls_back_to_auto(root, monkeypatch):
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3', '192.168.137.1'])
    runtime_config.set_overrides(root, 'network', {'address_mode': 'fixed', 'fixed_address': '192.168.137.1'})
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3'])
    cache.delete('lan:addr')
    assert lan_network.current_address() == '192.168.111.3'

def test_network_settings_api_superadmin_only(db, role):  # parametrize like test_service_settings
    ...  # GET /api/v1/security/services/network/ -> 200 for superadmin, 403 otherwise

def test_state_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(lan_network, 'STATE_DIR', tmp_path)
    lan_network.write_state('x', {'a': 1})
    assert lan_network.read_state('x') == {'a': 1}
    (tmp_path / 'y.json').write_text('{bad')
    assert lan_network.read_state('y') == {}
```

Clear `cache` (`lan:addr` and the runtime_config keys) in an autouse fixture, as `tests/test_service_settings.py` does.

- [ ] **Step 2: Run** `venv/Scripts/python.exe -m pytest tests/test_lan_network_core.py -q`. Expected: FAIL (`ModuleNotFoundError: apps.core.lan_network`).
- [ ] **Step 3: Implement** the module and the section. The section goes into `SECTIONS` like `meetings`. `ServiceSettingsView` already serves any non-system-config section, so no view change is needed. `name` uses `_choice('passmark.internal')`.
- [ ] **Step 4: Run** the same command. Expected: all PASS. Also run `tests/test_service_settings.py -q` (the alias must keep `NetworkStatusView` working).
- [ ] **Step 5: Commit** `feat(network): shared LAN name/address core and network settings section`.

---

### Task 2: Hosts, CSRF origins, QR address and the meetings default follow the name

**Files:**
- Create: `apps/core/lan_hosts.py`
- Modify: `config/settings/lan_sqlite.py:31-38`, `config/settings/development.py:80-85`, `apps/core/runtime_config.py` (`_meeting_defaults`), `apps/core/views.py` (`NetworkStatusView.get`)
- Test: `tests/test_lan_network_hosts.py`

**Interfaces:**
- Consumes: `lan_network.NAMES`, `lan_network.lan_ipv4s`, `runtime_config.network()`.
- Produces:
  - `LanAllowedHosts(static: list[str])` — a `list` subclass whose `__iter__` and `__contains__` yield `static` plus `lan_network.lan_ipv4s()` (cached 10 s). Django's `validate_host` iterates it, so new addresses are allowed without a restart. (This replaces the spec's "restart daphne" step: same effect, no downtime. Same-origin POSTs pass CSRF because Django compares the Origin with `request.get_host()`.)
  - `lan_network.trusted_origins(hosts) -> list[str]` — for each host: `https://{h}` (port 443), `https://{h}:8001`, `https://{h}:8443`.

- [ ] **Step 1: Write the failing tests**

```python
def test_allowed_hosts_include_current_ip(monkeypatch):
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['10.20.0.5'])
    hosts = LanAllowedHosts(['passmark.internal'])
    assert '10.20.0.5' in hosts and 'passmark.internal' in list(hosts)
    assert validate_host('10.20.0.5', hosts)

def test_trusted_origins_cover_port_443():
    assert 'https://passmark.internal' in lan_network.trusted_origins(['passmark.internal'])

def test_development_has_no_hardcoded_ip():
    src = (ROOT / 'config/settings/development.py').read_text()
    assert '192.168.111.8' not in src

def test_phone_url_is_the_name_when_enabled(root, monkeypatch):
    runtime_config.set_overrides(root, 'network', {'enabled': True})
    r = client_for(root).get('/api/v1/security/network/')
    assert r.json()['phone_url'] == 'https://passmark.internal/'

def test_meetings_default_is_the_name_when_enabled(root, settings):
    settings.JITSI_DOMAIN = '192.168.111.3:8443'
    runtime_config.set_overrides(root, 'network', {'enabled': True})
    assert runtime_config.meetings()['jitsi_domain'] == 'passmark.internal:8443'

def test_explicit_meetings_override_still_wins(root):
    runtime_config.set_overrides(root, 'network', {'enabled': True})
    runtime_config.set_overrides(root, 'meetings', {'jitsi_domain': 'meet.school.org'})
    assert runtime_config.meetings()['jitsi_domain'] == 'meet.school.org'
```

- [ ] **Step 2: Run** `venv/Scripts/python.exe -m pytest tests/test_lan_network_hosts.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `lan_sqlite`: `ALLOWED_HOSTS = LanAllowedHosts([...names, 'localhost', '127.0.0.1', *env ALLOWED_HOSTS])`, dropping the hard-coded `192.168.111.4`.
  - Both settings: `CSRF_TRUSTED_ORIGINS = lan_network.trusted_origins(<static hosts>)`, importing `lan_network` lazily-safe (it must not touch the DB at import).
  - `_meeting_defaults()`: when `network()['enabled']`, the default is `f'{NAME}:8443'`. Guard against recursion: read the stored `network` value directly, not via `meetings()`.
  - `phone_url`: `https://passmark.internal/` when enabled.
- [ ] **Step 4: Run** this file plus `tests/test_service_settings.py tests/test_production_settings.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(network): allow the current LAN address dynamically and advertise passmark.internal`.

---

### Task 3: Address watcher and Jitsi env file

**Files:**
- Create: `apps/core/lan_watch.py`, `apps/core/management/commands/lan_address.py`
- Modify: `apps/core/service_control.py:139-141` (jitsi argv), `config/settings/base.py` (`LAN_JITSI_CERT_DIR`)
- Test: `tests/test_lan_watch.py`

**Interfaces:**
- Consumes: `lan_network.current_address/read_state/write_state/NAME`, `service_control.run_action('jitsi', 'start')`, `record_admin_action`.
- Produces:
  - `lan_watch.check_once() -> dict | None` — returns `{'old': str|None, 'new': str}` when it acted, `None` when nothing changed or the address is `None`. It is a no-op unless `network()['enabled']`.
  - `lan_watch.write_jitsi_env(address: str) -> Path` — writes `deploy/state/jitsi-lan.env`, exactly:
    ```
    PUBLIC_URL=https://passmark.internal:8443
    JVB_ADVERTISE_IPS=<address>
    ```
  - `lan_watch.cert_covers(address: str) -> bool` — reads the SAN of `deploy/certs/lan.crt` with `cryptography`.
  - `lan_watch.reissue_cert(addresses: list[str]) -> bool` — runs `[sys.executable, 'deploy/make_lan_cert.py', '--ip', *addresses]` (argv, cwd `BASE_DIR`). The address list is the cert's existing SAN IPs plus the new one; `--new-ca` is never passed. On success it copies `lan.crt` → `<jitsi cert dir>/cert.crt` and `lan.key` → `cert.key`.
  - State `lan_address.json`: `{'address', 'changed_at', 'previous'}`.
  - Command: `manage.py lan_address show` prints the JSON state; exit code 0 when enabled, 3 when disabled (the serve script uses this). `manage.py lan_address watch [--interval 15]` loops `check_once()`.
  - `service_control._commands('jitsi','start')`: when `jitsi-lan.env` exists → `['compose', '--env-file', '.env', '--env-file', <abs state path>, 'up', '-d']`, else unchanged.

- [ ] **Step 1: Write the failing tests** (mock `service_control.run_action`, `subprocess.run` and `cert_covers`; `STATE_DIR` → `tmp_path`)

```python
def test_change_rewrites_jitsi_env_restarts_and_audits(root_enabled, fake_addr, calls):
    fake_addr('192.168.111.9')
    assert lan_watch.check_once() == {'old': None, 'new': '192.168.111.9'}
    assert 'JVB_ADVERTISE_IPS=192.168.111.9' in (tmp / 'jitsi-lan.env').read_text()
    assert calls.jitsi == [('jitsi', 'start')]
    assert AuditLog.objects.filter(action='LAN_ADDRESS_CHANGE').count() == 1

def test_same_address_does_nothing(...):        # second check_once() -> None, no extra calls
def test_no_address_never_writes_empty(...):    # fake_addr(None) -> None, no jitsi-lan.env written
def test_disabled_does_nothing(...):            # network enabled=False -> None
def test_uncovered_address_reissues_without_new_ca(...):
    # cert_covers -> False: subprocess argv contains '--ip', old SAN IPs and the new one; never '--new-ca'
def test_jitsi_argv_uses_both_env_files(tmp_path, settings):
    # with jitsi-lan.env present, _commands('jitsi','start')[0][0][:5] == ['compose','--env-file','.env','--env-file', str(path)]
```

- [ ] **Step 2: Run** `venv/Scripts/python.exe -m pytest tests/test_lan_watch.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the module, the command and the argv change. The jitsi cert dir comes from `LAN_JITSI_CERT_DIR`, else `CONFIG=` parsed from `<SERVICE_CONTROL_JITSI_DIR>/.env` (read-only) + `/web/keys`. The audit row uses `actor=None` and `target='lan_address'`.
- [ ] **Step 4: Run** this file plus `tests/test_service_control.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(network): address watcher keeps Jitsi and the LAN cert on the current address`.

---

### Task 4: DNS responder

**Files:**
- Create: `apps/core/lan_dns.py`, `apps/core/management/commands/lan_dns.py`
- Modify: `requirements.txt` (`dnslib==0.9.25`), `config/settings/base.py` (`LAN_DNS_UPSTREAM = env.list(..., default=['1.1.1.1', '8.8.8.8'])`, `LAN_DNS_PORT = env.int(..., default=53)`)
- Test: `tests/test_lan_dns.py`

**Interfaces:**
- Consumes: `lan_network.NAMES/CHECK_HOSTS/normalize_host/current_address/lan_ipv4s/write_state`, `runtime_config.network()`.
- Produces:
  - `decide(qname: str, qtype: str, cfg: dict, address: str | None) -> tuple[str, str | None]` — one of:
    - `('local', ip)`: name in `NAMES`, or in `CHECK_HOSTS` while `cfg['welcome_popup']`, with qtype `A`/`ANY` and an address.
    - `('empty', None)`: the same names with `AAAA`/other qtypes, or no address.
    - `('forward', None)`: everything else.
  - `upstreams() -> list[str]` — `LAN_DNS_UPSTREAM` minus this machine's own addresses and loopback.
  - `ClientStats` with `.seen(ip, now)` and `.snapshot(now) -> list[{'ip','first_seen','last_seen','queries_15m'}]`, keeping only clients seen in the last 15 min.
  - `LanDnsServer(bind: str, port: int)` — threaded UDP + TCP (`dnslib.server.DNSServer` with a custom resolver). TTL is 30 s for local answers. Forwarding uses `DNSRecord.send(upstream, 53, timeout=2)` over each upstream in turn; if all fail, SERVFAIL.
  - The status file `lan_dns.json` is written every 30 s: `{'running': True, 'bind': str, 'upstream_ok': bool, 'updated_at': iso, 'clients': snapshot}`. **No query names anywhere.**
  - Command: `manage.py lan_dns serve` binds `current_address()`, re-reads config and address every 10 s, and rebinds when the address changes.

- [ ] **Step 1: Write the failing tests**

```python
CFG = {'welcome_popup': True}
def test_name_resolves_to_current_address():
    assert lan_dns.decide('PassMark.Internal.', 'A', CFG, '10.0.0.5') == ('local', '10.0.0.5')
def test_aaaa_for_name_is_empty():
    assert lan_dns.decide('passmark.internal', 'AAAA', CFG, '10.0.0.5') == ('empty', None)
def test_no_address_gives_empty_not_stale():
    assert lan_dns.decide('passmark.internal', 'A', CFG, None) == ('empty', None)
def test_check_hosts_only_while_popup_on():
    assert lan_dns.decide('captive.apple.com', 'A', CFG, '10.0.0.5')[0] == 'local'
    assert lan_dns.decide('captive.apple.com', 'A', {'welcome_popup': False}, '10.0.0.5')[0] == 'forward'
def test_other_names_forward():
    assert lan_dns.decide('example.org', 'A', CFG, '10.0.0.5') == ('forward', None)
def test_upstream_loop_is_dropped(settings, monkeypatch):
    settings.LAN_DNS_UPSTREAM = ['192.168.111.3', '127.0.0.1', '1.1.1.1']
    monkeypatch.setattr(lan_network, 'lan_ipv4s', lambda: ['192.168.111.3'])
    assert lan_dns.upstreams() == ['1.1.1.1']
def test_stats_keep_counts_not_names():
    s = lan_dns.ClientStats(); s.seen('10.0.0.7', t0); s.seen('10.0.0.7', t0 + 5)
    snap = s.snapshot(t0 + 10)
    assert snap[0]['queries_15m'] == 2 and set(snap[0]) == {'ip','first_seen','last_seen','queries_15m'}
    assert s.snapshot(t0 + 16 * 60) == []
def test_udp_round_trip_and_servfail(monkeypatch):
    # LanDnsServer on 127.0.0.1, free port; upstreams() -> []; query passmark.internal -> A 127.0.0.1-bound address;
    # query example.org -> rcode SERVFAIL
```

- [ ] **Step 2: Run** `venv/Scripts/python.exe -m pip install dnslib==0.9.25`, then `venv/Scripts/python.exe -m pytest tests/test_lan_dns.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat(network): local DNS responder for passmark.internal and the welcome pop-up`.

---

### Task 5: Welcome pop-up (captive portal)

**Files:**
- Create: `apps/core/captive.py`, `templates/network/welcome.html` (standalone document, not the app shell; same `--t-*` tokens and fonts fallback as `accounts/auth_base.html`; no JS required)
- Modify: `config/settings/base.py` (`'apps.core.captive.CaptivePortalMiddleware'` **first** in `MIDDLEWARE`), `config/urls.py` (`welcome/`, `welcome/continue/`)
- Test: `tests/test_captive_portal.py`

**Interfaces:**
- Consumes: `lan_network.CHECK_HOSTS/normalize_host/NAME`, `runtime_config.network()`, `apps.accounts.net.client_ip`.
- Produces:
  - `CaptivePortalMiddleware`. It reads the raw `request.META['HTTP_HOST']` (never `get_host()`). Only when network `enabled` and `welcome_popup` and the host is in `CHECK_HOSTS`:
    - the client has continued → the host's success tuple for a known path, 404 for others;
    - otherwise → `302` to `http://passmark.internal/welcome/`.
    Everything else passes through.
  - `mark_continued(ip: str, hours: int) -> None` / `continued_clients() -> dict[str, float]` (ip → expiry). Stored as one cache dict `lan:continued`, capped at 5000 entries (oldest dropped).
  - `welcome` view (GET, public, HTTP allowed).
    - Buttons in this order: "Install the school certificate" (`/install-cert/`), then a form POSTing to `/welcome/continue/` labelled "Open PassMark".
    - Also an "install the app" line.
  - `welcome_continue` (POST, `csrf_exempt` — it only sets a per-IP flag; cookies may be Secure-only on HTTP).
    - It marks the client and answers `302` → `https://passmark.internal/`.

- [ ] **Step 1: Write the failing tests**

```python
def test_check_host_redirects_to_welcome(enabled_popup, client):
    r = client.get('/generate_204', HTTP_HOST='connectivitycheck.gstatic.com')
    assert r.status_code == 302 and r['Location'] == 'http://passmark.internal/welcome/'

def test_host_with_case_and_port_still_matches(enabled_popup, client):
    assert client.get('/hotspot-detect.html', HTTP_HOST='Captive.Apple.com:80').status_code == 302

@pytest.mark.parametrize('host,path,status,body', [
    ('connectivitycheck.gstatic.com', '/generate_204', 204, b''),
    ('captive.apple.com', '/hotspot-detect.html', 200, b'Success'),
    ('www.msftconnecttest.com', '/connecttest.txt', 200, b'Microsoft Connect Test'),
    ('detectportal.firefox.com', '/success.txt', 200, b'success'),
])
def test_after_continue_answers_online(enabled_popup, client, host, path, status, body):
    client.post('/welcome/continue/', REMOTE_ADDR='10.0.0.7')
    r = client.get(path, HTTP_HOST=host, REMOTE_ADDR='10.0.0.7')
    assert r.status_code == status and body in r.content

def test_continue_works_without_csrf_cookie(enabled_popup):
    c = Client(enforce_csrf_checks=True)
    r = c.post('/welcome/continue/', REMOTE_ADDR='10.0.0.8')
    assert r.status_code == 302 and r['Location'] == 'https://passmark.internal/'

def test_popup_off_passes_through(network_enabled_popup_off, client):
    r = client.get('/generate_204', HTTP_HOST='connectivitycheck.gstatic.com')
    assert r.status_code != 302

def test_welcome_page_is_public_over_http(client):
    r = client.get('/welcome/', HTTP_HOST='passmark.internal')
    assert r.status_code == 200 and b'/install-cert/' in r.content

def test_continued_list_is_capped():
    for i in range(5005): captive.mark_continued(f'10.1.{i // 250}.{i % 250}', 12)
    assert len(captive.continued_clients()) == 5000
```

- [ ] **Step 2: Run** `venv/Scripts/python.exe -m pytest tests/test_captive_portal.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - The welcome copy is wrapped in `{% trans %}`.
  - The page says "If this window closes, open https://passmark.internal in your browser."
  - Also add `/welcome/` to the public pages in `tests/test_pages.py` if that file lists them.
- [ ] **Step 4: Run** this file plus `tests/test_pages.py tests/test_audit_medium_low.py -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(network): welcome pop-up when a device joins the Wi-Fi`.

---

### Task 6: Network card and diagnostics page

**Files:**
- Create: `apps/core/lan_diagnostics.py`, `templates/admin_tools/network.html`
- Modify:
  - `apps/core/views.py`: add `NetworkDiagnosticsView`.
  - `config/urls.py`: `api/v1/security/network/diagnostics/` and `admin-tools/network/` via `role_page(..., ['superadmin'])`.
  - `templates/admin_tools/security.html`: a "Network name & welcome pop-up" card editing `/api/v1/security/services/network/`, plus a link from "Phones & network".
  - `templates/base.html`: a nav item inside the Security & system group; add `/admin-tools/network/` to its `is-open` path list.
  - `config/settings/base.py`: `LAN_ACCESS_POINTS`.
- Test: `tests/test_lan_diagnostics.py`

**Interfaces:**
- Consumes: `lan_network.*`, `lan_dns` status file, `captive.continued_clients()`, `runtime_config.network()/meetings()`, `lan_watch.cert_covers`, `session_admin.live_q`, `LoginSession.ip_address/user`.
- Produces:
  - `lan_diagnostics.access_points() -> list[tuple[str, str]]`. It parses `LAN_ACCESS_POINTS` (`name=ip`) and skips non-private or invalid IPs.
  - `ping(ip: str) -> float | None` (ms). argv on Windows: `['ping', '-n', '1', '-w', '1000', ip]`, else `['ping', '-c', '1', '-W', '1', ip]`. Timeout 3 s, no shell.
  - `server_mac(ip: str) -> str | None`. It parses `ipconfig /all` (Windows) or `ip -o link` + `ip -o addr` (Linux) and finds the interface holding `ip`. Unit-tested on fixture text.
  - `collect() -> dict` returns:
    - `address`: current address, mode and last change;
    - `name`: whether it resolves to the current address, asked over UDP from our own responder;
    - `dns`: running, bind, upstream_ok, queries in the last 15 min, stale if the status file is older than 90 s;
    - `popup`: on/off and the continued count;
    - `devices`: the DNS clients, each with `signed_in: [display_identifier…]` from live `LoginSession` rows with the same `ip_address`;
    - `access_points`: name, ip, ms or null;
    - `jitsi`: HTTPS reachable at `127.0.0.1:8443`, the `config.js` websocket host equals the name, JVB matches the current address, JWT on;
    - `certificate`: leaf expiry, covers the name, covers the current address, leaf matches `lan.key`, the Jitsi cert equals the leaf, root expiry;
    - `router_steps`: address and MAC;
    - `checks`: a list of `{'id', 'level': 'ok'|'warn'|'bad'}` like `NetworkStatusView`. A fixed address that vanished gives `warn` (id `fixed_address_missing`).
  - `GET /api/v1/security/network/diagnostics/` → `collect()`; `[IsActiveUser, IsSuperAdmin]`.

- [ ] **Step 1: Write the failing tests**

```python
def test_diagnostics_superadmin_only(db, role): ...      # 200 superadmin, 403 admin/teacher/student
def test_devices_join_signed_in_sessions(root, dns_status_with_client_10_0_0_7, live_session_from_10_0_0_7):
    d = client_for(root).get('/api/v1/security/network/diagnostics/').json()
    assert d['devices'][0]['ip'] == '10.0.0.7' and d['devices'][0]['signed_in']
def test_no_query_names_in_payload(root, dns_status):
    assert 'qname' not in json.dumps(client_for(root).get(URL).json())
def test_access_points_reject_public_and_bad(settings):
    settings.LAN_ACCESS_POINTS = ['hall=192.168.111.20', 'bad=8.8.8.8', 'x=notanip']
    assert lan_diagnostics.access_points() == [('hall', '192.168.111.20')]
def test_ping_uses_argv_without_shell(monkeypatch): ...   # captured subprocess.run kwargs: no shell=True, argv list
def test_server_mac_from_ipconfig_fixture(): ...
def test_stale_dns_status_is_bad(root, old_status_file): ... # checks has {'id': 'dns', 'level': 'bad'}
def test_vanished_fixed_address_warns(root, monkeypatch): ...
def test_page_requires_superadmin(client, admin_user): ... # /admin-tools/network/ -> 403 for admin, 200 superadmin
```

- [ ] **Step 2: Run** `venv/Scripts/python.exe -m pytest tests/test_lan_diagnostics.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - The page uses `page_header`, `.al-btn`, `--t-*` tokens and `.al-table-cards`. Data loads in `init()` with `Auth.apiFetch`, refreshing every 30 s while the tab is visible.
  - The router card prints from a hidden iframe, the same pattern as the class cards. No `alert()`.
  - Every check has a translated plain-language fix.
  - Don't add any new Tailwind utility the committed CSS lacks; otherwise do the `npm run build:css` + `?v=` bump in both shells.
- [ ] **Step 4: Run** this file plus `tests/test_service_settings.py tests/test_shell_chrome.py tests/test_nav_and_children_theme.py tests/test_trans_in_js.py -q`. Expected: PASS, except the nav test already failing on `main` (`test_security_group_holds_the_four_items_with_their_role_gates`). Note whether its failure changed.
- [ ] **Step 5: Commit** `feat(network): network settings card and diagnostics page`.

---

### Task 7: Serve script, firewall, docs and catalogs

**Files:**
- Modify: `deploy/serve-lan-https.ps1`, `deploy/firewall-lan.ps1`, `CLAUDE.md` (§0 entry "Community network name (`apps/core/lan_network.py`)" + header update line)
- Create: `docs/lan_network.md`
- Test: `tests/test_lan_serve_script.py` (static checks on the script text, like other deploy tests)

**Interfaces:**
- Consumes: `manage.py lan_address show` (exit 0 = enabled), `manage.py lan_address watch`, `manage.py lan_dns serve`.

- [ ] **Step 1: Write the failing tests**

```python
SRC = (ROOT / 'deploy/serve-lan-https.ps1').read_text()
def test_script_starts_dns_and_watcher(): assert 'lan_dns' in SRC and 'lan_address' in SRC and 'watch' in SRC
def test_port_80_endpoint_never_redirects():
    # the 443/80 endpoints are built by a helper; the :80 one never gets redirectHttp
    assert re.search(r'dual:80:[^"\n]*redirectHttp', SRC) is None
def test_firewall_opens_53_80_443():
    fw = (ROOT / 'deploy/firewall-lan.ps1').read_text()
    for p in ('53', '80', '443'): assert re.search(rf'Port\s*=\s*{p}\b', fw)
```

- [ ] **Step 2: Run** `venv/Scripts/python.exe -m pytest tests/test_lan_serve_script.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - **Serve script.** After the services step, if `manage.py lan_address show` exits 0:
    - start `lan_dns serve` and `lan_address watch` with `Start-Process -PassThru -WindowStyle Hidden`, logging to `logs/lan-dns.log` and `logs/lan-address.log`;
    - add daphne endpoints `dual:443:…` (with `$redirect` under `-Hardened`) and `dual:80:…` (never `redirectHttp`), each `-e` after the existing 8001 one;
    - first test each port with `Test-NetConnection`/`Get-NetTCPConnection`, and skip a busy one with a yellow warning;
    - stop both helper processes in `finally`;
    - print `https://passmark.internal/`.
  - **Firewall.** Add rules for UDP 53, TCP 53, TCP 80 and TCP 443 to the existing rule table.
  - **`docs/lan_network.md`:**
    - router steps (DNS = server address only, reserve the server's address by MAC, access points in bridge mode with DHCP off);
    - what each OS shows;
    - the welcome-pop-up trade-off;
    - the server-off behaviour;
    - why Windows Mobile Hotspot can't show the pop-up;
    - reinstalling apps installed from a number address.
  - **CLAUDE.md §0.** Cover:
    - the module ownership;
    - no `.env` writes (`jitsi-lan.env` instead);
    - env-only upstream/AP list;
    - no query names stored;
    - `CaptivePortalMiddleware` stays first;
    - `/welcome/continue/` is CSRF-exempt on purpose;
    - the tests.
  - **Catalogs.** Run `venv/Scripts/python.exe manage.py al_makemessages` and `venv/Scripts/python.exe manage.py bootstrap_translations --compile-only`.
- [ ] **Step 4: Run** this file, then all new files together:

  ```
  venv/Scripts/python.exe -m pytest tests/test_lan_network_core.py tests/test_lan_network_hosts.py tests/test_lan_watch.py tests/test_lan_dns.py tests/test_captive_portal.py tests/test_lan_diagnostics.py tests/test_lan_serve_script.py -q
  ```

  Then run `venv/Scripts/python.exe manage.py makemigrations --check --dry-run`. Expected: all PASS, "No changes detected".
- [ ] **Step 5: Manual check on this PC.**
  - Restart the serve script.
  - Confirm `nslookup passmark.internal <server ip>` returns the server address.
  - Confirm `https://passmark.internal/` opens with this PC's DNS pointed at itself.
  - Check that the diagnostics page shows all checks.
  - Join a meeting at `/live/` and check that the websocket goes to `wss://passmark.internal:8443`.
  - The pop-up itself needs the router: record it as untested if no router is available.
- [ ] **Step 6: Commit** `docs(network): serve script, firewall rules and the community network guide`.
