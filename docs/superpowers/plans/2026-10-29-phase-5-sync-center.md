# Phase 5 Implementation Plan: Offline Sync Center & Edge Conflict Resolution

Following the approved PassMark Online architectural roadmap, Phase 5 provides learners, teachers, and system administrators with complete transparency and control over offline-queued submissions, two-way delta synchronizations, and data conflict resolution.

## Initiatives

### 1. Offline Sync Management & Inspection Center (`/sync/`)
- **Frontend Console:** `templates/sync/sync_center.html`:
  - Visual status of the offline IndexedDB outbox vs. server queue.
  - Category breakdown:
    - Quiz & assessment attempts
    - Lesson notes & progress markers
    - Written paper marksheet updates
    - Chat & peer discussions
  - Manual "Sync Now" trigger with real-time progress indicators.
  - Detailed conflict viewer showing local vs. server timestamp, author, and payload comparison.

### 2. Conflict Resolution UI & Server Handshake
- Connects directly to `apps.sync.views.SyncViewSet`:
  - `POST /api/v1/sync/resolve_conflict/`
  - Allows selecting "Keep Local", "Keep Server", or "Merge".
- Clear audit logging for every resolution action.

### 3. Navigation Integration
- Add "Sync Center" / "Offline Status" to the main user dropdown / sidebar footer in `templates/base.html`.
- Route `/sync/` in `config/urls.py`.

---

## Test Plan
- `tests/test_sync_center_ui.py`:
  - Test `/sync/` loads for authenticated users.
  - Test conflict inspection and resolution workflow.
