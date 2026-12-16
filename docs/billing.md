# Subscriptions, Attempt Packs & Multi-Gateway Billing (`apps/billing`)

`apps.billing` manages **PassMark Online** commercial plans, checkout sessions, manual mobile-money/bank proof verification, constant-time HMAC webhook processing, ReportLab PDF receipts, and automatic minting/revocation of `ExamAccessGrant` entitlements.

---

## 1. Data Models

| Model | Table | Purpose |
|-------|-------|---------|
| `ExamPlan` | `billing_exam_plans` | Catalog entry for either a **Time Subscription** (`plan_kind='subscription'`, unlimited sittings for `valid_days` across `weekly` / `monthly` / `quarterly` / `annual` / `custom`) or an **Attempt Pack** (`plan_kind='pack'`, fixed `attempts_count` sittings valid for `valid_days`). Scoped optionally by `country_focus`, `exam_types`, and `subjects`. |
| `ExamOrder` | `billing_exam_orders` | Candidate or institution purchase order (`PMK-YYYYMMDD-XXXXXX`) tracking `amount`, `currency` (`SLE`, `NGN`, `GHS`, `USD`, `GBP`, `EUR`), `gateway`, `status` (`pending`, `awaiting_verification`, `paid`, `failed`, `cancelled`, `refunded`), provider IDs, and private manual payment proof (`evidence_file` in `BILLING_PRIVATE_ROOT`). |
| `PaymentGatewayConfig` | `billing_gateway_configs` | Per-provider runtime configuration (`is_enabled`, `mode`: `sandbox` \| `live`, non-secret merchant/account metadata, display instructions). |
| `PaymentGatewaySecret` | `billing_gateway_secrets` | Fernet-encrypted API keys and webhook secrets (`CONFIG_ENCRYPTION_KEY`), keyed by `(gateway, mode, field_name)` with a 4-character tail hint. |
| `PaymentWebhookEvent` | `billing_webhook_events` | Idempotency ledger with a unique `(gateway, event_id)` constraint preventing duplicate replay fulfillment. |
| `BillingReceipt` | `billing_receipts` | Sequential receipt (`PMK-RCP-YYYY-NNNNNN`) issued 1-to-1 with every fulfilled `ExamOrder`, carrying a signed `verification_token` and downloadable ReportLab PDF. |

---

## 2. Supported Payment Gateways (`apps/billing/gateways/`)

### Online Hosted Gateways
1. **Monime (`monime`)** — Primary Sierra Leone checkout (`SLE`, `USD`) supporting Orange Money SL, Afrimoney SL, local cards, and bank transfers. Verifies `Monime-Signature` (`t=<ts>,v1=<hmac>`) with replay-window enforcement plus server-to-server `fetch_state()`.
2. **Paystack (`paystack`)** — Nigeria (`NGN`), Ghana (`GHS` Mobile Money & cards), and `USD`. Verifies `X-Paystack-Signature` (HMAC-SHA512 over raw request bytes) and `/transaction/verify/<reference>`.
3. **Flutterwave (`flutterwave`)** — Pan-West-Africa (`NGN`, `GHS`, `SLE`, `USD`). Verifies webhook secret hash and server-side `/v3/transactions/<id>/verify` checking exact amount and currency.
4. **Stripe (`stripe`)** — International card & wallet checkout (`USD`, `GBP`, `EUR`) with `Stripe-Signature` HMAC verification.
5. **PayPal (`paypal`)** — International PayPal Orders v2 checkout (`USD`, `GBP`, `EUR`) with server-side order capture/state verification.

### Verified Manual Gateways
6. **Orange Money (`orange_money`)** — Displays merchant code / `*144#` USSD steps; candidate uploads transaction reference + optional slip image (`awaiting_verification`).
7. **Afrimoney (`afrimoney`)** — Displays merchant code / `*161#` USSD steps + proof submission.
8. **Bank Transfer (`bank_transfer`)** — Displays bank account instructions + proof submission.

Payment proof upload and staff verification apply **only** to these manual gateways (`kind == 'manual'`). An online-gateway order refuses proof and cannot be marked paid by staff; it settles only through its signed webhook or `gateway.fetch_state()`. Verify, reject and proof submission lock the order row and act only on `pending` / `awaiting_verification` orders, so a late rejection can't undo a payment. Webhooks are matched to the order's own gateway and sandbox/live mode.

---

## 3. Security & Fulfillment Invariants

- **Zero Return-URL Trust:** Visiting `/billing/return/<reference>/` never marks an `ExamOrder` paid based on URL query parameters. It queries `gateway.fetch_state()` server-to-server (requiring `state == 'paid'`, `currency == order.currency`, and `amount >= order.amount`) or displays live polling status until the signed webhook arrives.
- **Idempotent Atomic Grant Minting:** `fulfill_paid_order()` locks the `ExamOrder` row (`select_for_update()`), transitions `status='paid'`, mints a single `ExamAccessGrant(source='payment', order=order)` and `BillingReceipt`, and sends a receipt notification:
  - **Subscription Renewal Stacking:** Renewing an active time subscription sets `starts_at = max(now, current_active_expires_at)` so candidates never lose remaining days.
  - **Attempt Packs:** Sets `attempts_allowed = plan.attempts_count` valid for `plan.valid_days`.
- **Refund Revocation:** Marking an order `refunded` immediately revokes the linked `ExamAccessGrant` (`revoked_at = timezone.now()`, capping `attempts_allowed = attempts_used`) and appends a chained `AuditLog` entry.
- **Voucher Integration (`ExamAccessCode.plan`):** 10-character vouchers (`XXXX-XXXX-XX`) in `apps.exambank` can link directly to an `ExamPlan`, minting the exact subscription duration or attempt-pack allowance upon redemption at `/pricing/` or `/billing/`.

---

## 4. Web & API Endpoints

- **Candidate Pages:**
  - `/pricing/` — Currency-filterable plan & pack catalog + 10-character voucher redemption
  - `/billing/` — Active entitlements, order history, manual payment proof upload, and PDF receipt downloads
  - `/billing/return/<reference>/` — Post-checkout server verification & status screen
- **Admin Consoles:**
  - `/admin-tools/billing/` — `ExamPlan` CRUD, order audit table, 1-click manual slip verification/rejection, and refund action
  - `/admin-tools/billing/gateways/` — Encrypted sandbox/live credential manager, live **Test Connection** runner, and copyable webhook URLs
- **REST Endpoints (`/api/v1/billing/`):**
  - `GET /api/v1/billing/plans/` — Public active plans (or all plans for billing admins)
  - `POST /api/v1/billing/checkout/` — Create an `ExamOrder` and initialize hosted/manual checkout
  - `POST /api/v1/billing/orders/<reference>/manual-proof/` — Submit transaction reference & private receipt slip
  - `POST /api/v1/billing/orders/<reference>/verify/` / `reject/` / `refund/` — Admin order lifecycle actions
  - `GET /api/v1/billing/orders/<reference>/receipt.pdf` — Branded ReportLab PDF receipt
  - `POST /api/v1/billing/webhooks/<provider>/<mode>/` — Provider webhook receiver (`sandbox` \| `live`)

---

## 5. Configuration Precedence

Gateway secrets resolve in strict precedence order:
1. Environment variable `PASSMARK_<PROVIDER>_<SANDBOX|LIVE>_<FIELD>` (e.g. `PASSMARK_MONIME_LIVE_ACCESS_TOKEN`, `PASSMARK_PAYSTACK_LIVE_SECRET_KEY`). When set in `.env`, the UI marks the secret as environment-managed.
2. Fernet-encrypted `PaymentGatewaySecret` row saved via `/admin-tools/billing/gateways/`.

## 6. Access Expiry Reminders

`apps/notifications/expiry_reminders.py` reminds people **3 days and 1 day** before an
active `ExamAccessGrant` (subscription or attempt pack) ends:

- **Recipients:** the student, and every approved parent/guardian
  (`docs/guardian_portal.md`). A guardian's reminder names the child and links to
  `/pricing/?for=<child>`.
- **Once per window:** idempotency key `expiry:<grant>:<window>d:user:<recipient>`. A
  grant first seen inside the 1-day window gets only that reminder.
- **Skipped:** revoked grants, packs with no sittings left, inactive students, and
  access already covered past its end by a live grant with the same exam/subject scope
  (for example a stacked renewal).
- **Channels:** in-app `reminder` notification, plus email/SMS per the recipient's
  exam-alert preferences (`dispatch_alert`).
- **Schedule:** runs inside the hourly `apps.notifications.tasks.sweep_assessment_alerts_task`
  (result key `expiry_reminders`), and on demand with
  `python manage.py send_expiry_reminders [--dry-run]`.
