# Logos on PDFs and Printed Pages

Every generated PDF and printable HTML report in **PassMark Online** carries the **PassMark Online logo** (left) and, when scoped to a school or institution, the **institution's logo** (right).

---

## 1. Logo Sources

| Slot | Source | Fallback |
|------|--------|----------|
| **PassMark Online (left)** | `apps.core.pdf_branding.passmark_logo_path()` (`static/icons/icon-512.png`) | Empty spacer if file is absent |
| **Institution (right)** | `Organization.logo` via `apps.core.pdf_branding.institution_logo_path(org)` | Empty spacer when platform-wide or no logo uploaded |

A missing or unreadable image file never breaks a PDF or print view; its slot stays empty and logos always preserve their aspect ratio.

---

## 2. Branded Documents

| Document | Institution Slot |
|----------|------------------|
| **Billing Receipt PDF** (`apps/billing/` — `PMK-RCP-YYYY-NNNNNN`) | Buyer's `order.organization`, else buyer's `user.organization`, else platform-only |
| **Exam & Quiz Progress / Attempt / Class Reports** (`apps/exambank/views.py`, `/reports/`, `/exams/reports/`) | Candidate's `Organization`; class reports use the viewing staff member's `Organization` |
| **Access-Code Vouchers & Summary Reports** (`apps/exambank/services/code_exports.py`) | Exporter's `Organization`, or the shared `Organization` of the exported batch |
| **Question-Bank PDF Exports** (`apps/exambank/services/question_exports.py`) | Exporting user's `Organization` |
| **Generic Table Exports** (`utils/pdf_export.py`) | Explicit `organization=` argument, else requesting user's `Organization` |

---

## 3. Shared Helpers

- **ReportLab PDFs (`apps/core/pdf_branding.py`):**
  - `logo_header(org, center, *, width, height=None, logo_w=None)` — Platypus 3-column header (`PassMark Online | center flowable | Institution`).
  - `draw_logo(c, path, x, y, max_w, max_h, align)` / `draw_logos(c, org, *, left_x, right_x, y, max_w, max_h)` — Direct canvas drawing helpers.
- **Printable HTML (`apps/core/templatetags/al_print.py`, `templates/partials/print_brand.html`):**
  - `{% load al_print %}{% print_brand %}` — Print-only header by default; pass `screen=True` to render on screen as well, `institution=False` for platform-only documents, or `org=<Organization>` to override the institution.

All new PDF generators and printable views must use these helpers rather than custom logo-loading code.
