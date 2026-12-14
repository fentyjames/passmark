# Phase 4 Implementation Plan: Digital Portfolios, District Oversight & Vernacular Learning

Following the approved PassMark Online architectural roadmap, Phase 4 implements career progression, institutional multi-school monitoring, and low-literacy vernacular inclusivity.

## Initiatives

### 1. Student Digital Portfolio & Verifiable Academic Transcript
- **Model:** `StudentPortfolio` in `apps/curriculum/models.py`:
  - `student` (OneToOneField to `User`, `related_name='portfolio'`)
  - `headline` (max_length=200, e.g. "Science & Computing Scholar")
  - `visibility` (`public`, `organization`, `private`)
  - `featured_notebooks` (ManyToMany to `apps.labs.Notebook`)
  - `skills` (JSONField: list of competency tags)
  - `social_links` (JSONField: web/social links)
  - `is_transcript_public` (BooleanField)
- **Transcript Generator:** `generate_academic_transcript_pdf(student)` in `apps/curriculum/transcript.py`:
  - Official multi-term academic record.
  - Full course completion & grades, paper assessment scores with WAEC equivalents (`A1`–`F9`), and verified certificate numbers with verification codes.
  - Signed by Principal/Registrar with QR verification code URL.
- **Views & Endpoints:**
  - `GET /api/v1/curriculum/portfolio/<uuid:student_id>/`
  - `PUT /api/v1/curriculum/portfolio/me/`
  - `GET /portfolio/<uuid:student_id>/` (Public/shareable responsive portfolio template)
  - `GET /api/v1/curriculum/transcript/<uuid:student_id>/` (Download verifiable transcript PDF)

### 2. District / Ministry Multi-School Inspection Dashboard
- **Role & Permissions:** Leverages `User.ROLE_AUDITOR` with `IsAuditorOrAdmin` permission class.
- **Analytics Engine:** `apps/curriculum/services/district_analytics.py`:
  - Aggregates data across all schools in the district/organization hierarchy:
    - Total students and instructional staff by school.
    - Attendance rates rollup (Present vs Absent/Excused).
    - Gender parity indicators: male vs female enrollment, retention rate, and assessment average.
    - Paper assessment and WAEC grade distribution across schools.
- **Views & Endpoints:**
  - `GET /api/v1/curriculum/district-inspection/`
  - `GET /district/dashboard/` (Server-rendered responsive inspection console with Tailwind CSS + Alpine.js metric cards and school comparison tables)

### 3. Krio Vernacular Scaffolding & Audio-First Inclusivity
- **Vernacular Service:** `apps/curriculum/services/vernacular.py`:
  - Curated MBSSE science & mathematics terminology dictionary with Krio explanations.
  - Audio navigation cue mapping for low-literacy learners.
  - Krio AI tutoring prompt adapter for bilingual explanations.
- **Endpoints:**
  - `GET /api/v1/curriculum/vernacular/glossary/`
  - `GET /api/v1/curriculum/vernacular/cues/`

---

## Verification Strategy
- Regression tests for all existing Phase 1, 2, and 3 suites.
- Dedicated unit and integration tests:
  - `tests/test_student_portfolio.py`
  - `tests/test_district_inspection.py`
  - `tests/test_vernacular_scaffolding.py`
