# System configuration (`/admin-tools/system-config/`)

Platform-wide settings for **SMS**, **email (SMTP)** and **AI models**, plus
read-only status for storage, backups and security integrations. Upload
scanning, the local Ollama model, Jitsi, MediaMTX and sign-in sessions stay on
**Security settings** (`/admin-tools/security/`). Each setting is changed on
one page only.

## Who can use it

| Who | Access |
|---|---|
| Super admin | Full access, held by role |
| Platform admin (role `admin`, **no organisation**) | Only after being granted `analytics.systemconfig_manage` (Django admin → user → permissions) |
| An institution's admin, auditor, teacher, student or parent | Never. These settings apply to the whole platform. |

The check is `apps.accounts.permissions.can_manage_platform_config`. The
sidebar link shows only to super admins. A granted platform admin opens the
URL directly.

## Where values come from

1. **Settings / `.env`** are the defaults (`SMS_*`, `EMAIL_*`, `DEFAULT_FROM_EMAIL`).
2. **Overrides saved on the page** are `SystemConfig` rows `security.sms`,
   `security.email` and `security.ai_providers`, stored and validated by
   `apps.core.runtime_config`. Because they live under `security.*`, the
   admin-level `/api/v1/system-config/` hides them and Django admin shows them
   read-only. "Reset" (`null`) returns a field to the `.env` default.
3. **Secrets** (API keys, the SMTP password, the SMS webhook secret) never sit
   in those rows. They are handled by `apps.core.secrets_store`:
   - If the environment variable is set, it **wins**. The page shows "set in
     the server configuration" and won't save over it. This is the preferred
     setup.
   - Otherwise the secret is saved Fernet-encrypted in `SystemSecret`
     (`system_secrets` table).
   - The page only ever learns *set / not set / where from*, plus the last
     four characters of keys that are at least 20 characters long.
   - `.env` is never written.

| Secret | Environment variable |
|---|---|
| `sms.api_key` | `SMS_HTTP_API_KEY` |
| `sms.webhook_secret` | `SMS_WEBHOOK_SECRET` |
| `email.password` | `EMAIL_HOST_PASSWORD` |
| `ai.openai.api_key` | `OPENAI_API_KEY` |
| `ai.anthropic.api_key` | `ANTHROPIC_API_KEY` |
| `ai.gemini.api_key` | `GEMINI_API_KEY` |

### Encryption key and rotation

`CONFIG_ENCRYPTION_KEY` takes a Fernet key or any long passphrase. It may be a
comma-separated list: the first key encrypts and every key can decrypt. If it
is empty, the encryption key is derived from `DATA_SECRET_KEY` (which defaults
to `SECRET_KEY`); changing that key makes saved secrets unreadable (the page then
says "save it again"). `SECRET_KEY` itself can be rotated safely once
`DATA_SECRET_KEY` is set: see docs/secret_keys.md.

To rotate the key:

1. Set `CONFIG_ENCRYPTION_KEY=new,old` and restart.
2. Run `python manage.py reencrypt_config_secrets`.
3. Remove `old` from the list and restart.

## Server-side URLs (SSRF fence)

The SMS gateway URL and the AI base URLs are addresses the **server** connects
to, so `apps.core.outbound` fences them:

- **HTTPS only.** No `user:pass@`, no query string or fragment.
- **No private addresses.** Loopback, private, link-local, CGNAT (Tailscale)
  and reserved addresses are refused, as are `localhost`, `*.local`,
  `*.internal`, `*.lan` and bare host names. This is checked when you save
  and **again on every send**, against what the name resolves to at that
  moment.
- **LAN exception.** A gateway on the school network (for example an SMS
  modem) is allowed only after its host is added to
  `CONFIG_ALLOWED_PRIVATE_HOSTS` in `.env`. Plain `http` is accepted for
  those hosts.
- **No redirects.** Redirects are never followed, so a redirect can't send a
  key to another host.

URLs set in `.env` are trusted as they are.

## Online AI providers

All AI runs on the local Ollama server unless **both** of these are true:

1. The server `.env` sets `AI_ONLINE_PROVIDERS_ALLOWED=true`. This is a hard
   switch: while it is off, saved choices are ignored, the page refuses to
   turn a provider on, and the connection tests make no outbound call.
2. A provider is allowed on the page and has an API key.

Behaviour once enabled:

- **Scope.** Online AI providers (`OpenAI`, `Anthropic`, `Gemini` via `apps/core/ai/`) power **ExamBank AI workflows** (drafting candidate questions, worked explanations, and second-opinion answer-key auditing in `apps/exambank/services/`) when selected or configured as default.
- **Fallback.** If the configured online provider fails (missing key, timeout, quota, or network outage), `apps/core/ai/` falls back cleanly to the configured fallback provider (such as local Ollama) or returns a clear `provider_unavailable` error envelope.
- **Adapters.** `apps/core/ai/providers.py` calls each provider directly over HTTPS with `requests` (no heavy vendor SDKs required):
  - API keys travel strictly in request headers (`x-goog-api-key` for Gemini, never `?key=` query strings).
  - Provider failures map to deterministic short error codes; raw upstream bodies and credentials are never logged.
- **Connection test.** The **Test** action lists the account's available models (zero token spend).
- **Data boundary.** When an online provider is selected for ExamBank AI drafting or auditing, the prompt and target question stem/options are sent to that provider.

Signing up with an email address does not give API access. Each provider needs
an API key from its developer console, and API use is usually billed
separately from chat subscriptions (ChatGPT Plus, Claude Pro, Gemini
Advanced).

## SMS and email

- **SMS.** `apps/notifications/sms.py` reads `runtime_config.sms()` and
  `secrets_store` on every send, so changes apply without a restart.
  - "Send a test SMS" queues one real message (purpose `test`) and delivers
    it immediately.
  - The audit log keeps only the masked number.
- **Email.** Senders should use `apps.core.mailer` (`send`,
  `get_connection`, `is_enabled`). The password-reset link and the welcome
  email already do.
  - If nothing is overridden, this is exactly Django's default connection.
  - SMTP errors become codes. Server replies can echo the user name, so they
    are never shown.

## Audit

Every change goes through `record_admin_action`, which writes rows to the hash
chain:

- `SERVICE_SETTINGS_CHANGED`
- `CONFIG_SECRET_SET`, `CONFIG_SECRET_ROTATED`, `CONFIG_SECRET_REMOVED`
  (these name the secret, never its value or hint)
- `SMS_TEST_SENT`, `EMAIL_TEST_SENT` (records the recipient's domain only)
- `AI_PROVIDER_TESTED`

## API

All endpoints require the same capability. With session authentication,
DRF's CSRF check applies to every write.

| Method | Path | |
|---|---|---|
| GET | `/api/v1/platform-config/` | sections, secret status, storage/backup/integration status |
| PUT | `/api/v1/platform-config/sections/<sms\|email\|ai_providers>/` | partial `{field: value}`; `null` = server default |
| PUT / DELETE | `/api/v1/platform-config/secrets/<name>/` | `{"value": "..."}`; never echoed back |
| POST | `/api/v1/platform-config/test/<sms\|email\|ollama\|openai\|anthropic\|gemini>/` | `{phone}` / `{to}` / — |

Tests: `tests/test_platform_config.py`.
