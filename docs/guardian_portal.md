# Parent / Guardian Portal

Parents and guardians follow a linked child's results and pay for the child's
exam access. Everything rests on a consent-based `GuardianLink`
(`apps/accounts/models.py`); the rules live in one module,
`apps/accounts/guardians.py`, so every surface asks the same question:

> Is there an **approved** link from this guardian to this **active** student?

## Linking (`/family/`, `/api/v1/guardian-links/`)

| Step | Who | How |
|---|---|---|
| Request | `parent` / `guardian` accounts (and platform staff) | `/family/` form → `POST /api/v1/guardian-links/` with `student_email` **or** `student_phone`, plus `relationship` |
| Approve / decline | the child, or an admin in scope (never the guardian) | dashboard card or `/family/` → `POST …/<id>/approve/` · `…/<id>/reject/` |
| Remove | either side | `DELETE …/<id>/` |

- A request **never reveals whether an account exists**: the reply is always
  `202` with the same body, and an unmatched request is stored as a row with
  `student = NULL` (de-duplicated by the keyed `identifier_digest`). Only
  student-role, active accounts can be matched.
- Until approved, the guardian sees only the masked identifier they typed
  (`requested_hint`, e.g. `k•••@school.sl`).
- The child gets an in-app notification linking to `/family/`.
- A decision is final (`400` on a second decision); approval stamps
  `approved_by` / `approved_at`. Admin decisions write a hash-chained audit row
  (`GUARDIAN_LINK_APPROVE` / `GUARDIAN_LINK_REJECT`).

## Reports (`/reports/`)

`apps/exambank/services/reports.py` (`can_view_student`, `attempts_in_scope`)
lets an approved guardian read the child's:

- progress page — `/reports/?student=<child uuid>`; a guardian with children
  lands on the first child, with a picker for the rest;
- per-attempt pages and PDF/Excel exports
  (`/exams/progress/attempts/<id>/…`, `/exams/reports/students/<id>/pdf|xlsx/`);
  guardian exports write an `EXAM_REPORT_EXPORT` audit row like staff exports.

Guardians are **not** staff: no class reports, no delete or delete-request
rights, and practice/quiz "start" buttons are hidden on a child's report.
Pending, rejected or unlinked children answer `404`.

## Dashboard

- Guardians see a **My children** card (`templates/dashboard/_my_children.html`):
  papers finished, average, weakest subject, current exam access, and
  *View report* / *Buy access* actions. The candidate stat blocks are hidden
  for guardian accounts.
- Students with pending requests see an approve/decline card
  (`templates/dashboard/_guardian_requests.html`).

## Paying for a child

`ExamOrder.beneficiary` (nullable) marks an order a guardian pays for a child:

- `user` stays the **payer** — gateway customer, manual proof uploads,
  receipt "Paid By", return page access;
- `order.recipient` (beneficiary, else payer) **gets the grant**: subscription
  stacking and the per-user fulfilment lock use the recipient.
- `services.start_checkout(..., beneficiary=child)` and
  `POST /api/v1/billing/checkout/ {"beneficiary_id": …}` accept only a child
  with an approved link to the payer at checkout time.
- `/pricing/?for=<child uuid>` pre-selects the child in the checkout dialog's
  **Who is this for?** choice.
- Fulfilment rules are unchanged (CLAUDE.md §0.6): grants are still minted only
  by verified webhooks, server-side `fetch_state`, or staff verification of a
  manual slip. Staff cannot verify an order they paid for **or** receive.

Tests: `tests/test_guardian_portal.py`.
