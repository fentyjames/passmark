# Policies, refund requests and personal data

## Policy pages

`/privacy/`, `/terms/` and `/refund-policy/` are templates in `templates/policies/`, served by
`apps/core/policies.py`. The wording is a draft until a lawyer has reviewed it. It does not yet name
the legal entity behind PassMark Online or a governing law.

- Change `POLICY_VERSION` when the meaning of a policy changes. It is also the "Last updated" date.
- Sign-up (`/register/`, Google, Apple) stores `terms_version` and `terms_accepted_at` in `User.metadata`.
  `accept_terms: true` is required by `POST /api/v1/auth/register/`. Accounts created earlier, or by
  a school or administrator, have no recorded acceptance.
- Retention periods on the privacy page come from `LOGIN_ATTEMPT_RETENTION_DAYS` and
  `AUDIT_LOG_RETENTION_DAYS`. Update the page when a new kind of data or provider is added.

## Refund requests

The rule lives only in `apps/billing/refunds.py`:

| Reason | Allowed when |
|---|---|
| Changed mind | Within `REFUND_WINDOW_DAYS` (7) of payment and no timed exam started on the grant |
| Charged twice | Any paid order |
| Charged without access | A pending, failed or cancelled order |

Redeemed vouchers have no order, so they cannot be requested.

1. The payer uses **Request refund** on `/billing/`. Platform finance staff get a notification.
2. Staff open `/admin-tools/billing/#refund-requests`, check the charge, and send the money back in the
   provider's own dashboard or by mobile money. **PassMark does not move the money.**
3. Staff enter that payment's reference and choose **Mark refunded**. The order becomes `refunded`, its
   access ends, any referral reward is cancelled and the customer is told. **Decline** needs a reason.

A refund reported by the provider, or made with "Mark refunded & revoke", closes an open request too.

## Personal data

- **Download:** Settings → Download my data (`GET /api/v1/users/my-data/`, `apps/accounts/data_export.py`).
  It leaves out answer keys, secrets and other people's details.
- **Delete:** Settings → Delete account. An account with results or any order is anonymised, because
  orders must be kept; otherwise it is deleted.
- **Expired sign-in tokens** are removed nightly at 03:30 (`flush-expired-tokens`, needs Celery beat).
