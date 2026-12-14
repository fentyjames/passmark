"""Shared devices (school labs, family phones) are the norm for PassMark, so
client-side state that belongs to one user must not leak to, or be sent as,
the next user on the same browser.

- Offline outbox rows carry the user_id that queued them, and AlSync replays
  only the current user's rows (otherwise student A's queued quiz answers are
  submitted with student B's token); the pending counter counts the same rows.
- Private per-user localStorage (context-panel notes, the AI tutor draft, the
  chat outbox, "continue where you left off") goes through Auth.userKey().

The JS isn't executed here; these guard the source against regressions.
"""
import re
from pathlib import Path

from django.conf import settings

ROOT = Path(settings.BASE_DIR)


def read(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


def test_auth_exposes_user_scoping_helpers():
    base = read('templates/base.html')
    assert re.search(r'\buserId\(\)\s*\{', base)
    assert re.search(r'\buserKey\(base\)\s*\{', base)


def test_outbox_rows_are_stamped_with_their_user():
    offline = read('static/js/offline.js')
    enqueue = offline[offline.index('enqueue(entry) {'):]
    assert 'user_id: currentUserId()' in enqueue[:300]


def test_sync_replays_only_the_current_users_rows():
    sync = read('static/js/offline-sync.js')
    assert 'AlOffline.currentUserId()' in sync
    assert re.search(r'!e\.user_id\s*\|\|\s*e\.user_id\s*===\s*me', sync)


def test_pending_count_matches_what_sync_replays():
    assert 'outboxCount(window.AlOffline.currentUserId())' in read('templates/base.html')
    assert re.search(r'!r\.user_id\s*\|\|\s*r\.user_id\s*===\s*userId', read('static/js/offline.js'))


def test_private_local_state_is_keyed_per_user():
    # No direct localStorage access with the old shared keys.
    checks = {
        'templates/partials/context_panel.html': r"localStorage\.\w+Item\('al-notes'",
        'static/js/al_ai.js': r'localStorage\.\w+Item\(DRAFT_KEY',
        'templates/base.html': r"localStorage\.\w+Item\(this\.KEY",
    }
    for rel, pattern in checks.items():
        assert not re.search(pattern, read(rel)), f'{rel} uses an unscoped key'
    assert "Auth.userKey('al-notes')" in read('templates/partials/context_panel.html')
    assert 'Auth.userKey(DRAFT_KEY)' in read('static/js/al_ai.js')
    assert "Auth.userKey('al-continue')" in read('templates/base.html')
