# Chat AI Summaries Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add on-demand AI summaries to `/chat/` for documents, conversations, and threads/selections, shown in a private side-panel with optional "Share to chat".

**Architecture:** A new `ai_tutor/services/summaries.py` (mirrors `flashcards.py`) produces markdown summaries via the existing Ollama client. Documents are summarized through a cached `AttachmentSummary` model + a `ChatMessageViewSet.summarize_attachment` endpoint; conversations/threads/selections through a live `ChatRoomViewSet.summarize` endpoint. A reusable summary aside-panel in `templates/chat/index.html` drives all four triggers.

**Tech Stack:** Django 5, DRF, SQLite (dev), Ollama (local LLM via `ai_tutor/services/ollama_client.py`), `DocumentProcessor` (PDF/DOCX/TXT/MD text extraction), Alpine.js + Tailwind (CDN), `marked` (markdown render), Playwright (smoke verify).

## Global Constraints

- Not a git repo — "commit" steps are checkpoint notes only (no `git` runs).
- Run Django via `venv/Scripts/python.exe manage.py … --settings=config.settings.development`.
- Test command for unit/API tests: `venv/Scripts/python.exe manage.py test apps.chat.tests --settings=config.settings.development` (the module path; `apps.chat` alone errors with a NoneType path).
- Summaries are **prose returned as markdown** — no JSON parsing.
- Document summaries are **cached** (`AttachmentSummary`, one-to-one on attachment); conversation/thread/selection summaries are **never stored**.
- Summarizable attachment kinds = exactly `('pdf', 'doc')` (`EXT_KIND` maps `.pdf`→pdf and `.docx/.txt/.md`→doc).
- Permissions: any member who can see the room may summarize and may regenerate. Throttle (not role) is the guard. Dev settings disable throttling (`DEFAULT_THROTTLE_RATES = {}`), so tests are not throttled.
- Result display: private aside-panel; "Share to chat" reuses the existing send path (no new endpoint).
- Default Ollama model from `settings.OLLAMA_DEFAULT_MODEL`; pass `model=None` to use it.
- Dev server **caches templates** — after editing `templates/chat/index.html`, restart runserver or verify on a throwaway `--noreload` port.

---

### Task 1: Summaries service module

**Files:**
- Create: `ai_tutor/services/summaries.py`
- Test: `apps/chat/tests.py` (append class `SummaryServiceTests`)

**Interfaces:**
- Consumes: `ai_tutor.services.ollama_client.get_ollama_client()` → client with `.generate(prompt, model=None, temperature=0.3) -> OllamaResponse(.content)`; `ai_tutor.services.document_processor.DocumentProcessor().process_file(path) -> ExtractedDocument(.content)`.
- Produces:
  - `EmptySourceError(ValueError)`
  - `SOURCE_CHAR_LIMIT = 12000`, `MAX_MESSAGES = 120`, `TRANSCRIPT_CHAR_LIMIT = 12000`
  - `summarize_document(text, *, title='', model=None) -> str` (markdown; raises `EmptySourceError` on blank)
  - `summarize_conversation(messages, *, mode, model=None) -> str` where `messages` is a list of `{'sender_name','content','created_at'}`; raises `EmptySourceError` on no usable content
  - `extract_document_text(path) -> str` (raises `EmptySourceError` when unsupported/empty)

- [ ] **Step 1: Write the failing tests**

Append to `apps/chat/tests.py`:

```python
from unittest.mock import patch, MagicMock


class SummaryServiceTests(APITestCase):
    """Unit tests for ai_tutor.services.summaries (Ollama client mocked)."""

    def _client(self, content='## Summary\n- a\n- b'):
        client = MagicMock()
        client.generate.return_value = MagicMock(content=content)
        client.default_model = 'test-model'
        return client

    def test_summarize_document_passes_text_and_returns_markdown(self):
        from ai_tutor.services import summaries
        client = self._client('## Overview\nHello')
        with patch.object(summaries, 'get_ollama_client', return_value=client):
            out = summaries.summarize_document('The mitochondria is the powerhouse.',
                                               title='bio.pdf')
        self.assertEqual(out, '## Overview\nHello')
        prompt = client.generate.call_args.kwargs['prompt']
        self.assertIn('powerhouse', prompt)

    def test_summarize_document_empty_raises(self):
        from ai_tutor.services import summaries
        with self.assertRaises(summaries.EmptySourceError):
            summaries.summarize_document('   ')

    def test_summarize_document_truncates_long_text(self):
        from ai_tutor.services import summaries
        client = self._client()
        long_text = 'x' * (summaries.SOURCE_CHAR_LIMIT + 5000)
        with patch.object(summaries, 'get_ollama_client', return_value=client):
            summaries.summarize_document(long_text)
        prompt = client.generate.call_args.kwargs['prompt']
        # source portion is capped; prompt should not carry the full oversized body
        self.assertLess(len(prompt), summaries.SOURCE_CHAR_LIMIT + 2000)

    def test_summarize_conversation_builds_transcript(self):
        from ai_tutor.services import summaries
        client = self._client('## Overview\nrecap')
        msgs = [{'sender_name': 'Ada', 'content': 'ship it Friday', 'created_at': 'x'},
                {'sender_name': 'Bo', 'content': 'agreed', 'created_at': 'y'}]
        with patch.object(summaries, 'get_ollama_client', return_value=client):
            out = summaries.summarize_conversation(msgs, mode='recent')
        self.assertEqual(out, '## Overview\nrecap')
        prompt = client.generate.call_args.kwargs['prompt']
        self.assertIn('Ada', prompt)
        self.assertIn('ship it Friday', prompt)

    def test_summarize_conversation_empty_raises(self):
        from ai_tutor.services import summaries
        with self.assertRaises(summaries.EmptySourceError):
            summaries.summarize_conversation([], mode='recent')
        with self.assertRaises(summaries.EmptySourceError):
            summaries.summarize_conversation(
                [{'sender_name': 'A', 'content': '   ', 'created_at': 'x'}], mode='recent')
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `venv/Scripts/python.exe manage.py test apps.chat.tests.SummaryServiceTests --settings=config.settings.development`
Expected: FAIL/ERROR — `ModuleNotFoundError: No module named 'ai_tutor.services.summaries'`.

- [ ] **Step 3: Implement the service**

Create `ai_tutor/services/summaries.py`:

```python
"""AI summaries for chat: documents and conversations (markdown out)."""
import logging

from .ollama_client import get_ollama_client

logger = logging.getLogger(__name__)

SOURCE_CHAR_LIMIT = 12000      # cap document text fed to the model
MAX_MESSAGES = 120             # cap messages fed for a conversation summary
TRANSCRIPT_CHAR_LIMIT = 12000  # cap total conversation transcript chars


class EmptySourceError(ValueError):
    """Raised when there is no text to summarize (→ HTTP 400)."""


def extract_document_text(path):
    """Extract plain text from a document file via DocumentProcessor.

    Raises EmptySourceError when the type is unsupported or yields no text.
    """
    from .document_processor import DocumentProcessor
    try:
        doc = DocumentProcessor().process_file(path)
    except (ValueError, ImportError, FileNotFoundError, OSError) as exc:
        logger.info("extract_document_text failed for %s: %s", path, exc)
        raise EmptySourceError('cannot extract text')
    text = (doc.content or '').strip()
    if not text:
        raise EmptySourceError('no extractable text')
    return text


def summarize_document(text, *, title='', model=None):
    """Return a concise markdown summary of a document's text.

    Raises EmptySourceError on blank input. Model-unreachable exceptions
    propagate; the caller maps them to a 503.
    """
    source = (text or '').strip()
    if not source:
        raise EmptySourceError('empty document text')

    truncated = len(source) > SOURCE_CHAR_LIMIT
    source = source[:SOURCE_CHAR_LIMIT]
    cut_note = ('\n\n(NOTE: the document was truncated; summarize what is shown.)'
                if truncated else '')

    prompt = (
        "You are summarizing a document for a student.\n"
        f"Title: {title or 'Untitled'}\n"
        "Write a short overview paragraph, then a '## Key points' markdown bullet "
        "list of the most important ideas. If the document clearly defines terms "
        "or states takeaways, include them. Return MARKDOWN only, no preamble.\n\n"
        f"DOCUMENT:\n{source}{cut_note}"
    )
    client = get_ollama_client()
    response = client.generate(prompt=prompt, model=model, temperature=0.3)
    return (response.content or '').strip()


def summarize_conversation(messages, *, mode, model=None):
    """Return a markdown recap of a list of chat messages.

    `messages` is a list of {'sender_name','content','created_at'} dicts.
    Raises EmptySourceError when nothing usable remains.
    """
    usable = [m for m in (messages or []) if (m.get('content') or '').strip()]
    if not usable:
        raise EmptySourceError('no messages to summarize')

    usable = usable[-MAX_MESSAGES:]
    lines, total = [], 0
    # keep the most recent messages if we blow the char budget
    for m in reversed(usable):
        line = f"{m.get('sender_name') or 'Someone'}: {(m.get('content') or '').strip()}"
        if total + len(line) > TRANSCRIPT_CHAR_LIMIT and lines:
            break
        lines.append(line)
        total += len(line)
    transcript = '\n'.join(reversed(lines))

    lead = ("Catch the reader up on what they missed in this chat."
            if mode == 'since_read'
            else "Recap this chat discussion for someone skimming it.")
    prompt = (
        f"{lead}\n"
        "Return MARKDOWN with these sections, omitting any that have nothing: "
        "'## Overview', '## Key points', '## Decisions', '## Action items', "
        "'## Open questions'. Be concise. Return markdown only, no preamble.\n\n"
        f"CONVERSATION:\n{transcript}"
    )
    client = get_ollama_client()
    response = client.generate(prompt=prompt, model=model, temperature=0.3)
    return (response.content or '').strip()
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe manage.py test apps.chat.tests.SummaryServiceTests --settings=config.settings.development`
Expected: PASS (5 tests OK).

- [ ] **Step 5: Checkpoint**

Note: "Task 1 done — summaries service + 5 unit tests green."

---

### Task 2: AttachmentSummary cache model

**Files:**
- Modify: `apps/chat/models.py` (add `AttachmentSummary` after `SavedMessage`, before `ChatAuditLog`)
- Create: `apps/chat/migrations/0004_attachmentsummary.py` (via `makemigrations`)
- Test: `apps/chat/tests.py` (append class `AttachmentSummaryModelTests`)

**Interfaces:**
- Consumes: `MessageAttachment` (existing).
- Produces: `AttachmentSummary(attachment OneToOne, summary, model, created_by, created_at, updated_at)`, `related_name='summary'`, table `chat_attachment_summaries`.

- [ ] **Step 1: Write the failing test**

Append to `apps/chat/tests.py`:

```python
class AttachmentSummaryModelTests(APITestCase):
    def test_one_to_one_cache_row(self):
        from apps.chat.models import MessageAttachment, AttachmentSummary
        u = User.objects.create_user(email='m@x.test', password='pw')
        room = ChatRoom.objects.create(name='R', room_type=ChatRoom.TYPE_GROUP)
        msg = RoomMessage.objects.create(room=room, sender=u, content='see file')
        att = MessageAttachment.objects.create(
            message=msg, file='chat/attachments/2026/06/att_y.pdf',
            original_name='y.pdf', kind='pdf', size_bytes=10,
            content_type='application/pdf')
        row = AttachmentSummary.objects.create(
            attachment=att, summary='## S', model='m', created_by=u)
        self.assertEqual(att.summary, row)               # reverse one-to-one
        self.assertEqual(str(row.attachment_id), str(att.id))
```

- [ ] **Step 2: Run it to verify it fails**

Run: `venv/Scripts/python.exe manage.py test apps.chat.tests.AttachmentSummaryModelTests --settings=config.settings.development`
Expected: FAIL — `ImportError: cannot import name 'AttachmentSummary'`.

- [ ] **Step 3: Add the model**

In `apps/chat/models.py`, insert after the `SavedMessage` class (before `class ChatAuditLog`):

```python
class AttachmentSummary(models.Model):
    """Cached AI summary of a document attachment (shared across viewers)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    attachment = models.OneToOneField(
        MessageAttachment, on_delete=models.CASCADE, related_name='summary',
    )
    summary = models.TextField()            # markdown
    model = models.CharField(max_length=120, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
        related_name='attachment_summaries',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'chat_attachment_summaries'

    def __str__(self):
        return f"summary of {self.attachment_id}"
```

- [ ] **Step 4: Make and run the migration**

Run: `venv/Scripts/python.exe manage.py makemigrations chat --settings=config.settings.development`
Expected: creates `apps/chat/migrations/0004_attachmentsummary.py`.
Run: `venv/Scripts/python.exe manage.py migrate chat --settings=config.settings.development`
Expected: applies `0004` OK.

- [ ] **Step 5: Run the test to verify it passes**

Run: `venv/Scripts/python.exe manage.py test apps.chat.tests.AttachmentSummaryModelTests --settings=config.settings.development`
Expected: PASS.

- [ ] **Step 6: Checkpoint**

Note: "Task 2 done — AttachmentSummary model + migration 0004."

---

### Task 3: Document summary endpoint (+ throttle)

**Files:**
- Modify: `apps/chat/views.py` (imports; add `AISummaryThrottle`; add `summarize_attachment` + `_summary_payload` to `ChatMessageViewSet`)
- Modify: `config/settings/base.py` (add `'ai_summary'` rate)
- Test: `apps/chat/tests.py` (append class `DocumentSummaryAPITests`)

**Interfaces:**
- Consumes: `ai_tutor.services.summaries.summarize_document`, `extract_document_text`, `EmptySourceError`; `AttachmentSummary` model; `ChatMessageViewSet.get_object()` (gates room access).
- Produces: `POST /api/v1/chat-messages/<id>/summarize-attachment/` body `{attachment_id}`, query `?regenerate=true`; response `{summary, model, cached, created_at, updated_at, attachment_id, original_name}`. `AISummaryThrottle(UserRateThrottle)` with `scope='ai_summary'`.

- [ ] **Step 1: Write the failing tests**

Append to `apps/chat/tests.py`:

```python
class DocumentSummaryAPITests(APITestCase):
    def setUp(self):
        from apps.chat.models import MessageAttachment
        self.u = User.objects.create_user(email='ds@x.test', password='pw')
        self.outsider = User.objects.create_user(email='out@x.test', password='pw')
        self.room = ChatRoom.objects.create(name='Docs', room_type=ChatRoom.TYPE_GROUP)
        RoomMembership.objects.create(room=self.room, user=self.u)
        self.msg = RoomMessage.objects.create(room=self.room, sender=self.u, content='file')
        self.pdf = MessageAttachment.objects.create(
            message=self.msg, file='chat/attachments/2026/06/att_a.pdf',
            original_name='a.pdf', kind='pdf', size_bytes=10,
            content_type='application/pdf')
        self.img = MessageAttachment.objects.create(
            message=self.msg, file='chat/attachments/2026/06/att_b.png',
            original_name='b.png', kind='image', size_bytes=10,
            content_type='image/png')
        self.client.force_authenticate(self.u)

    def _url(self, regen=False):
        u = f'/api/v1/chat-messages/{self.msg.id}/summarize-attachment/'
        return u + ('?regenerate=true' if regen else '')

    @patch('ai_tutor.services.summaries.extract_document_text', return_value='body text')
    @patch('ai_tutor.services.summaries.summarize_document', return_value='## S\n- x')
    def test_cache_miss_then_hit(self, mock_sum, mock_ext):
        from apps.chat.models import AttachmentSummary
        res = self.client.post(self._url(), {'attachment_id': str(self.pdf.id)}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertFalse(res.data['cached'])
        self.assertEqual(res.data['summary'], '## S\n- x')
        self.assertEqual(AttachmentSummary.objects.filter(attachment=self.pdf).count(), 1)
        # second call → cache hit, model not called again
        res2 = self.client.post(self._url(), {'attachment_id': str(self.pdf.id)}, format='json')
        self.assertTrue(res2.data['cached'])
        self.assertEqual(mock_sum.call_count, 1)

    @patch('ai_tutor.services.summaries.extract_document_text', return_value='body text')
    @patch('ai_tutor.services.summaries.summarize_document', side_effect=['first', 'second'])
    def test_regenerate_overwrites(self, mock_sum, mock_ext):
        self.client.post(self._url(), {'attachment_id': str(self.pdf.id)}, format='json')
        res = self.client.post(self._url(regen=True), {'attachment_id': str(self.pdf.id)}, format='json')
        self.assertEqual(res.data['summary'], 'second')
        self.assertEqual(mock_sum.call_count, 2)

    def test_unsupported_kind_400(self):
        res = self.client.post(self._url(), {'attachment_id': str(self.img.id)}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_missing_attachment_404(self):
        import uuid as _uuid
        res = self.client.post(self._url(), {'attachment_id': str(_uuid.uuid4())}, format='json')
        self.assertEqual(res.status_code, 404)

    def test_outsider_no_access_404(self):
        self.client.force_authenticate(self.outsider)
        res = self.client.post(self._url(), {'attachment_id': str(self.pdf.id)}, format='json')
        self.assertEqual(res.status_code, 404)

    @patch('ai_tutor.services.summaries.extract_document_text',
           side_effect=__import__('ai_tutor.services.summaries', fromlist=['EmptySourceError']).EmptySourceError)
    def test_no_text_400(self, mock_ext):
        res = self.client.post(self._url(), {'attachment_id': str(self.pdf.id)}, format='json')
        self.assertEqual(res.status_code, 400)
```

- [ ] **Step 2: Run them to verify they fail**

Run: `venv/Scripts/python.exe manage.py test apps.chat.tests.DocumentSummaryAPITests --settings=config.settings.development`
Expected: FAIL — 404s for the summarize route (action not registered yet).

- [ ] **Step 3: Add the throttle, imports, and endpoint**

In `apps/chat/views.py`:

3a. Add to the top imports — add `settings` and the throttle base:

```python
from django.conf import settings
from rest_framework.throttling import UserRateThrottle
```

3b. Add `AttachmentSummary` to the `.models` import line:

```python
from .models import (
    AbuseReport, AttachmentSummary, ChatRequest, ChatRoom, MessageAttachment,
    MessageReaction, MessageReceipt, RoomMembership, RoomMessage, SavedMessage,
    UserBlock,
)
```

3c. After `User = get_user_model()` (around line 30), add the throttle class:

```python
class AISummaryThrottle(UserRateThrottle):
    """Per-user rate limit for AI summary endpoints (rate from DEFAULT_THROTTLE_RATES;
    absent in dev settings → no throttling)."""
    scope = 'ai_summary'
```

3d. In `ChatMessageViewSet`, add after the `saved` action (end of the class, ~line 521):

```python
    # ── AI summaries ─────────────────────────────────────────────────────
    def _summary_payload(self, att, row, *, cached):
        return {
            'summary': row.summary, 'model': row.model, 'cached': cached,
            'created_at': row.created_at.isoformat(),
            'updated_at': row.updated_at.isoformat(),
            'attachment_id': str(att.id), 'original_name': att.original_name,
        }

    @action(detail=True, methods=['post'], url_path='summarize-attachment',
            throttle_classes=[AISummaryThrottle])
    def summarize_attachment(self, request, pk=None):
        """Summarize a document attachment (pdf/doc). Cached per attachment;
        ?regenerate=true re-runs the model."""
        msg = self.get_object()                       # gates room access (404)
        from ai_tutor.services.summaries import (
            summarize_document, extract_document_text, EmptySourceError)

        att = msg.attachments.filter(id=request.data.get('attachment_id')).first()
        if att is None:
            return Response({'detail': 'Attachment not found.'},
                            status=status.HTTP_404_NOT_FOUND)
        if att.kind not in ('pdf', 'doc'):
            return Response({'detail': "This file type can't be summarized."},
                            status=status.HTTP_400_BAD_REQUEST)

        regen = str(request.query_params.get('regenerate', '')).lower() in ('1', 'true', 'yes')
        cached = AttachmentSummary.objects.filter(attachment=att).first()
        if cached and not regen:
            return Response(self._summary_payload(att, cached, cached=True))

        model = request.data.get('model') or None
        try:
            text = extract_document_text(att.file.path)
            summary = summarize_document(text, title=att.original_name, model=model)
        except EmptySourceError:
            return Response({'detail': 'No readable text to summarize.'},
                            status=status.HTTP_400_BAD_REQUEST)
        except Exception:
            return Response(
                {'detail': 'The AI is unavailable right now (the local model may be offline).'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE)

        row, _ = AttachmentSummary.objects.update_or_create(
            attachment=att,
            defaults={'summary': summary,
                      'model': model or settings.OLLAMA_DEFAULT_MODEL,
                      'created_by': request.user})
        return Response(self._summary_payload(att, row, cached=False))
```

3e. In `config/settings/base.py`, add the rate to `DEFAULT_THROTTLE_RATES` (line ~243):

```python
    'DEFAULT_THROTTLE_RATES': {
        'anon': '100/min',
        'user': '200/min',
        'ai_summary': '20/min',
    },
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe manage.py test apps.chat.tests.DocumentSummaryAPITests --settings=config.settings.development`
Expected: PASS (6 tests).

- [ ] **Step 5: Checkpoint**

Note: "Task 3 done — document summary endpoint + throttle, 6 API tests green."

---

### Task 4: Conversation / thread / selection endpoint

**Files:**
- Modify: `apps/chat/views.py` (add `summarize` action to `ChatRoomViewSet`)
- Test: `apps/chat/tests.py` (append class `ConversationSummaryAPITests`)

**Interfaces:**
- Consumes: `ai_tutor.services.summaries.summarize_conversation`, `EmptySourceError`, `MAX_MESSAGES`; `services._display_name`; `ChatRoomViewSet._get_room/_require_visible` (existing).
- Produces: `POST /api/v1/chat-rooms/<slug>/summarize/` body `{mode, limit?, message_id?, message_ids?, model?}`; response `{summary, model, mode, message_count}`.

- [ ] **Step 1: Write the failing tests**

Append to `apps/chat/tests.py`:

```python
class ConversationSummaryAPITests(APITestCase):
    def setUp(self):
        self.u = User.objects.create_user(email='cs@x.test', password='pw')
        self.outsider = User.objects.create_user(email='cso@x.test', password='pw')
        self.room = ChatRoom.objects.create(name='Talk', room_type=ChatRoom.TYPE_GROUP)
        RoomMembership.objects.create(room=self.room, user=self.u)
        self.m1 = RoomMessage.objects.create(room=self.room, sender=self.u, content='first')
        self.m2 = RoomMessage.objects.create(room=self.room, sender=self.u, content='second')
        self.reply = RoomMessage.objects.create(room=self.room, sender=self.u,
                                                content='reply', reply_to=self.m1)
        self.client.force_authenticate(self.u)

    def _url(self):
        return f'/api/v1/chat-rooms/{self.room.slug}/summarize/'

    @patch('ai_tutor.services.summaries.summarize_conversation', return_value='## Overview\nok')
    def test_recent_mode(self, mock_sum):
        res = self.client.post(self._url(), {'mode': 'recent'}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['summary'], '## Overview\nok')
        self.assertEqual(res.data['mode'], 'recent')
        self.assertGreaterEqual(res.data['message_count'], 3)

    @patch('ai_tutor.services.summaries.summarize_conversation', return_value='thread recap')
    def test_thread_mode(self, mock_sum):
        res = self.client.post(self._url(),
                               {'mode': 'thread', 'message_id': str(self.m1.id)}, format='json')
        self.assertEqual(res.status_code, 200)
        # root + its reply
        self.assertEqual(res.data['message_count'], 2)

    @patch('ai_tutor.services.summaries.summarize_conversation', return_value='sel recap')
    def test_selection_mode(self, mock_sum):
        res = self.client.post(self._url(),
                               {'mode': 'selection',
                                'message_ids': [str(self.m1.id), str(self.m2.id)]}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['message_count'], 2)

    def test_thread_missing_message_404(self):
        import uuid as _uuid
        res = self.client.post(self._url(),
                               {'mode': 'thread', 'message_id': str(_uuid.uuid4())}, format='json')
        self.assertEqual(res.status_code, 404)

    def test_empty_selection_400(self):
        # no valid ids → empty transcript → EmptySourceError → 400 (no mock: real fn raises)
        import uuid as _uuid
        res = self.client.post(self._url(),
                               {'mode': 'selection', 'message_ids': [str(_uuid.uuid4())]},
                               format='json')
        self.assertEqual(res.status_code, 400)

    def test_outsider_403(self):
        self.client.force_authenticate(self.outsider)
        res = self.client.post(self._url(), {'mode': 'recent'}, format='json')
        self.assertEqual(res.status_code, 403)
```

- [ ] **Step 2: Run them to verify they fail**

Run: `venv/Scripts/python.exe manage.py test apps.chat.tests.ConversationSummaryAPITests --settings=config.settings.development`
Expected: FAIL — summarize route not registered (404), so most assertions fail.

- [ ] **Step 3: Add the endpoint**

In `apps/chat/views.py`, add to `ChatRoomViewSet` after the `attachments` action (around line 228):

```python
    @action(detail=True, methods=['post'], throttle_classes=[AISummaryThrottle])
    def summarize(self, request, slug=None):
        """Summarize a conversation, a thread, or a selection of messages
        (live; never stored). mode: recent | since_read | thread | selection."""
        room = self._get_room()
        self._require_visible(room)
        from ai_tutor.services.summaries import (
            summarize_conversation, EmptySourceError, MAX_MESSAGES)

        requested_mode = request.data.get('mode') or 'recent'
        mode = requested_mode
        base = room.messages.filter(is_deleted=False).select_related('sender')
        msgs = []

        if mode == 'thread':
            root = base.filter(id=request.data.get('message_id')).first()
            if root is None:
                return Response({'detail': 'Message not found.'},
                                status=status.HTTP_404_NOT_FOUND)
            msgs = [root] + list(base.filter(reply_to=root).order_by('created_at'))
        elif mode == 'selection':
            ids = request.data.get('message_ids') or []
            msgs = list(base.filter(id__in=ids).order_by('created_at')[:MAX_MESSAGES])
        elif mode == 'since_read':
            membership = room.memberships.filter(user=request.user).first()
            last = membership.last_read_at if membership else None
            if last:
                msgs = list(base.filter(created_at__gt=last)
                            .order_by('created_at')[:MAX_MESSAGES])
            if not msgs:
                mode = 'recent'

        if mode == 'recent' and not msgs:
            limit = min(int(request.data.get('limit', 50)), MAX_MESSAGES)
            msgs = list(base.order_by('-created_at')[:limit])[::-1]

        payload_msgs = [{
            'sender_name': services._display_name(m.sender),
            'content': m.content or '',
            'created_at': m.created_at.isoformat(),
        } for m in msgs]

        model = request.data.get('model') or None
        try:
            summary = summarize_conversation(payload_msgs, mode=mode, model=model)
        except EmptySourceError:
            detail = ('Nothing new to summarize.'
                      if requested_mode == 'since_read' else 'Nothing to summarize.')
            return Response({'detail': detail}, status=status.HTTP_400_BAD_REQUEST)
        except Exception:
            return Response(
                {'detail': 'The AI is unavailable right now (the local model may be offline).'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE)

        return Response({'summary': summary,
                         'model': model or settings.OLLAMA_DEFAULT_MODEL,
                         'mode': mode, 'message_count': len(payload_msgs)})
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `venv/Scripts/python.exe manage.py test apps.chat.tests.ConversationSummaryAPITests --settings=config.settings.development`
Expected: PASS (6 tests).

- [ ] **Step 5: Run the whole chat suite**

Run: `venv/Scripts/python.exe manage.py test apps.chat.tests --settings=config.settings.development`
Expected: all green (66 prior + 23 new = 89).

- [ ] **Step 6: Checkpoint**

Note: "Task 4 done — conversation/thread/selection endpoint; full chat suite green."

---

### Task 5: Frontend — summary panel + triggers

**Files:**
- Modify: `templates/chat/index.html` (state, summary aside-panel, header buttons, attachment button, message-toolbar thread button, selection mode, methods)

**Interfaces:**
- Consumes: `POST /api/v1/chat-messages/<id>/summarize-attachment/`, `POST /api/v1/chat-rooms/<slug>/summarize/`, existing `Auth.apiFetch`, `marked`, `send()`/composer post path, `showToast`.
- Produces: `chatApp()` state `summaryOpen/summaryLoading/summaryError/summaryTitle/summaryMarkdown/summarySource/selectMode/selectedIds`; methods `runSummary/summarizeAttachment/summarizeConversation/summarizeThread/toggleSelectMode/toggleSelect/summarizeSelection/shareSummary/regenerateSummary/closeSummary`.

> No automated test here (inline template JS); Task 6's Playwright script is the gate. After edits, **restart runserver** (template cache).

- [ ] **Step 1: Add state**

In `templates/chat/index.html`, find the state block near the power-actions state (the line `mentionOpen: false, mentionItems: [], mentionIndex: 0, mentionStart: -1,`) and add after it:

```javascript
    summaryOpen: false, summaryLoading: false, summaryError: '',
    summaryTitle: '', summaryMarkdown: '', summarySource: null,
    selectMode: false, selectedIds: [],
```

- [ ] **Step 2: Reset on room switch**

In `openRoom`, find the reset line `this.forwardFor = null; this.showSaved = false; this.mentionOpen = false;` and append:

```javascript
      this.summaryOpen = false; this.summaryLoading = false; this.summaryError = '';
      this.summarySource = null; this.selectMode = false; this.selectedIds = [];
```

- [ ] **Step 3: Add the header buttons**

Find the Saved header button (`@click="toggleSaved()" data-tip="Saved messages"` … `🔖`) and add immediately after it:

```html
              <button @click="summarizeConversation('since_read')" data-tip="Summarize conversation"
                      class="w-8 h-8 rounded-lg text-muted hover:text-text hover:bg-surf2 transition-colors"
                      :class="summaryOpen && summarySource && summarySource.type==='convo' ? 'bg-surf2 text-text':''">✨</button>
              <button @click="toggleSelectMode()" data-tip="Select messages to summarize"
                      class="w-8 h-8 rounded-lg text-muted hover:text-text hover:bg-surf2 transition-colors"
                      :class="selectMode ? 'bg-surf2 text-text':''">☑</button>
```

- [ ] **Step 4: Add the attachment Summarize button**

In the non-image attachment card, find the `view` button (`x-show="['pdf','video','doc','sheet','slides'].includes(a.kind)" @click="viewAttachment(a)"`) and add after it (still inside the same flex row):

```html
                                        <button x-show="['pdf','doc'].includes(a.kind)" @click="summarizeAttachment(m, a)"
                                                class="text-[10px] text-violet-600 font-medium px-1.5 py-0.5 rounded border border-violet-300 hover:bg-violet-50">✨ Summarize</button>
```

- [ ] **Step 5: Add the thread Summarize button to the message toolbar**

In the `msg-actions` toolbar, find the Forward button (`@click="openForward(m)" data-tip="Forward"`) and add after it:

```html
                        <button x-show="(m.reply_count || 0) > 0 || repliesOf(m).length" @click="summarizeThread(m)" data-tip="Summarize thread" class="text-[11px] px-1 hover:bg-surf2 rounded">✨</button>
```

> `repliesOf(m)` is defined in Step 9. If the message payload lacks a `reply_count`, the helper counts loaded replies; the button simply hides when there are none.

- [ ] **Step 6: Add per-row selection checkboxes**

In the message row container (find `<div class="msg-row flex flex-col group"`), add a checkbox just inside it, before the bubble wrapper `<div class="max-w-[78%] relative">`:

```html
                    <label x-show="selectMode" class="flex items-center gap-1 mb-1 text-[10px] text-muted cursor-pointer">
                      <input type="checkbox" :checked="selectedIds.includes(m.id)"
                             @change="toggleSelect(m.id)" class="accent-violet-600" />
                      <span>select</span>
                    </label>
```

- [ ] **Step 7: Add the selection floating bar**

Immediately after the messages scroll container `<div id="msgScroll" …>…</div>` closes, add (a sibling, before the composer):

```html
            <div x-show="selectMode && selectedIds.length" x-cloak
                 class="absolute left-1/2 -translate-x-1/2 bottom-24 z-30 flex items-center gap-2 bg-surface border border-border rounded-full shadow-lg px-3 py-1.5">
              <span class="text-xs text-muted" x-text="selectedIds.length + ' selected'"></span>
              <button @click="summarizeSelection()" class="text-xs font-medium text-violet-600 hover:underline">✨ Summarize</button>
              <button @click="selectedIds = []" class="text-xs text-muted hover:text-text">Clear</button>
            </div>
```

> The chat column already needs a positioning context for the absolute bar; if the parent isn't `relative`, add `relative` to the messages `<section>`/column wrapper class.

- [ ] **Step 8: Add the summary aside-panel**

After the Saved panel `<aside x-show="showSaved" …>…</aside>` closes, add:

```html
            <aside x-show="summaryOpen" x-cloak class="w-80 border-l border-border overflow-y-auto shrink-0 p-3 bg-surface flex flex-col">
              <div class="flex items-center justify-between mb-2">
                <p class="text-[10px] font-mono text-muted uppercase tracking-widest truncate" x-text="'✨ ' + summaryTitle"></p>
                <button @click="closeSummary()" class="text-muted hover:text-text text-sm shrink-0">✕</button>
              </div>
              <div x-show="summaryLoading" class="text-xs text-muted py-6 text-center">Summarizing…</div>
              <div x-show="summaryError" class="text-xs text-red-500 py-4">
                <p x-text="summaryError"></p>
                <button @click="retrySummary()" class="mt-2 text-sky font-medium">Retry</button>
              </div>
              <div x-show="!summaryLoading && !summaryError && summaryMarkdown"
                   class="prose prose-sm max-w-none text-sm text-text leading-relaxed flex-1"
                   x-html="renderMarkdown(summaryMarkdown)"></div>
              <div x-show="!summaryLoading && summaryMarkdown" class="flex items-center gap-2 mt-3 pt-2 border-t border-border">
                <button @click="shareSummary()" class="text-xs font-medium text-violet-600 hover:underline">✨ Share to chat</button>
                <button @click="copyText(summaryMarkdown)" class="text-xs text-muted hover:text-text">⧉ Copy</button>
                <button x-show="summarySource && summarySource.type==='doc'" @click="regenerateSummary()"
                        class="text-xs text-muted hover:text-text">↻ Regenerate</button>
              </div>
            </aside>
```

> `renderMarkdown` and `copyText` may already exist in this file (used by other panels). Reuse them; only add `renderMarkdown` if missing — see Step 9.

- [ ] **Step 9: Add the methods**

In `chatApp()`, add after the power-action methods (after `mentionKey(e){…}`):

```javascript
    // ── AI summaries ──────────────────────────────────────────────────────
    renderMarkdown(md) {
      try { return window.marked ? marked.parse(md || '') : (md || ''); }
      catch (e) { return md || ''; }
    },
    repliesOf(m) {
      return (this.messages || []).filter(x => x.reply_to && (x.reply_to.id === m.id || x.reply_to === m.id));
    },
    async runSummary({ url, body, title, source }) {
      this.summaryOpen = true; this.summaryLoading = true;
      this.summaryError = ''; this.summaryMarkdown = '';
      this.summaryTitle = title; this.summarySource = source;
      this.showSaved = false; this.showGallery = false;
      let res;
      try {
        res = await Auth.apiFetch(url, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(body) });
      } catch (e) { res = null; }
      this.summaryLoading = false;
      if (res && res.ok) {
        const d = await res.json();
        this.summaryMarkdown = d.summary || '';
        if (!this.summaryMarkdown) this.summaryError = 'The AI returned an empty summary.';
      } else if (res && res.status === 429) {
        this.summaryError = 'Slow down — too many summaries. Try again in a moment.';
      } else if (res && (res.status === 400 || res.status === 404)) {
        let d = {}; try { d = await res.json(); } catch (e) {}
        this.summaryError = d.detail || 'Nothing to summarize.';
      } else {
        this.summaryError = 'The AI is unavailable right now (the local model may be offline).';
      }
    },
    summarizeAttachment(m, a) {
      this.runSummary({
        url: `/api/v1/chat-messages/${m.id}/summarize-attachment/`,
        body: { attachment_id: a.id },
        title: 'Summary · ' + a.name,
        source: { type: 'doc', messageId: m.id, attachmentId: a.id, name: a.name },
      });
    },
    regenerateSummary() {
      const s = this.summarySource;
      if (!s || s.type !== 'doc') return;
      this.runSummary({
        url: `/api/v1/chat-messages/${s.messageId}/summarize-attachment/?regenerate=true`,
        body: { attachment_id: s.attachmentId },
        title: 'Summary · ' + s.name,
        source: s,
      });
    },
    summarizeConversation(mode) {
      if (!this.active) return;
      this.runSummary({
        url: `/api/v1/chat-rooms/${this.active.slug}/summarize/`,
        body: { mode: mode || 'recent' },
        title: mode === 'recent' ? 'Recent discussion' : 'Catch me up',
        source: { type: 'convo', mode: mode || 'recent' },
      });
    },
    summarizeThread(m) {
      if (!this.active) return;
      this.runSummary({
        url: `/api/v1/chat-rooms/${this.active.slug}/summarize/`,
        body: { mode: 'thread', message_id: m.id },
        title: 'Thread summary',
        source: { type: 'convo', mode: 'thread', messageId: m.id },
      });
    },
    toggleSelectMode() {
      this.selectMode = !this.selectMode;
      if (!this.selectMode) this.selectedIds = [];
    },
    toggleSelect(id) {
      const i = this.selectedIds.indexOf(id);
      if (i === -1) this.selectedIds.push(id); else this.selectedIds.splice(i, 1);
    },
    summarizeSelection() {
      if (!this.active || !this.selectedIds.length) return;
      this.runSummary({
        url: `/api/v1/chat-rooms/${this.active.slug}/summarize/`,
        body: { mode: 'selection', message_ids: [...this.selectedIds] },
        title: this.selectedIds.length + ' selected messages',
        source: { type: 'convo', mode: 'selection' },
      });
    },
    retrySummary() {
      const s = this.summarySource; if (!s) return;
      if (s.type === 'doc') this.summarizeAttachment({ id: s.messageId }, { id: s.attachmentId, name: s.name });
      else if (s.mode === 'thread') this.summarizeThread({ id: s.messageId });
      else if (s.mode === 'selection') this.summarizeSelection();
      else this.summarizeConversation(s.mode);
    },
    async shareSummary() {
      if (!this.active || !this.summaryMarkdown) return;
      const text = '✨ **Summary**\n\n' + this.summaryMarkdown;
      const res = await Auth.apiFetch(`/api/v1/chat-rooms/${this.active.slug}/send/`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ content: text }) });
      if (res && res.ok) this.showToast('Shared', 'Summary posted to the chat.');
      else this.showToast('Error', 'Could not post the summary.');
    },
    closeSummary() { this.summaryOpen = false; },
```

> If `copyText(text)` does not already exist in this file, add a minimal version mirroring `copyMessage`'s fallback (it does exist from sub-project 2's Copy button — reuse it).

- [ ] **Step 10: Restart the dev server and eyeball it**

Restart runserver (template cache). Open `/chat/`, open a room with a PDF/doc attachment, click **✨ Summarize** on the file → panel opens, shows "Summarizing…", then markdown. Click the header **✨** → conversation recap. Toggle **☑**, check two messages, click the floating **✨ Summarize**. Confirm **Share to chat** posts a message and **↻ Regenerate** re-runs for docs.

- [ ] **Step 11: Checkpoint**

Note: "Task 5 done — summary panel + four triggers + share/regenerate wired."

---

### Task 6: Smoke verify + regression + memory

**Files:**
- Create: `chat_summary_verify.py`
- Modify: memory `chat_rich_media.md` + `MEMORY.md`

- [ ] **Step 1: Start a throwaway server**

Run (background): `venv/Scripts/python.exe manage.py runserver 8022 --noreload --settings=config.settings.development`
Wait until `http://localhost:8022/login/` returns 200.

- [ ] **Step 2: Write the smoke test**

Create `chat_summary_verify.py` (LIVE Ollama; honors `BASE`/`PASSMARK_BASE`):

```python
"""Smoke-verify chat AI summaries (sub-project 3) at /chat/.

Seeds a text document attachment via the API, then in the browser: summarizes
the document (panel renders markdown), shares it to chat, regenerates it, and
summarizes the conversation. Honors BASE/PASSMARK_BASE (default :8001).
Requires a running Ollama (this PC has one).
"""
import io, json, os, sys, urllib.request
from playwright.sync_api import sync_playwright

BASE = os.environ.get('PASSMARK_BASE') or os.environ.get('BASE') or 'http://localhost:8001'
ROOT = '[x-data="chatApp()"]'

passed, failed = 0, 0
def check(name, ok):
    global passed, failed
    print(('PASS' if ok else 'FAIL'), '-', name)
    if ok: passed += 1
    else: failed += 1

def api(path, data=None, token=None, method='POST', form=None):
    url = BASE + path
    headers = {}
    if token: headers['Authorization'] = 'Bearer ' + token
    if form is not None:
        import urllib.request as u
        boundary = '----alf'
        body = b''
        for k, v in form['fields'].items():
            body += (f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n').encode()
        fn, content, ctype = form['file']
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{fn}"\r\n'
                 f'Content-Type: {ctype}\r\n\r\n').encode() + content + b'\r\n'
        body += (f'--{boundary}--\r\n').encode()
        headers['Content-Type'] = f'multipart/form-data; boundary={boundary}'
        req = u.Request(url, data=body, headers=headers, method='POST')
        return json.loads(u.urlopen(req).read())
    headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(url, data=json.dumps(data or {}).encode(),
                                 headers=headers, method=method)
    return json.loads(urllib.request.urlopen(req).read())

# login
tokens = api('/api/v1/auth/login/', {'email': 'admin@passmark.online', 'password': 'Admin@12345'})
access = tokens.get('access') or tokens.get('access_token')
refresh = tokens.get('refresh') or tokens.get('refresh_token')
check('login', bool(access))

# create a room + post a text-document attachment + a couple of messages
room = api('/api/v1/chat-rooms/', {'name': 'Summary Smoke Room'}, token=access)
slug = room['slug']
api(f'/api/v1/chat-rooms/{slug}/send/', token=access, form={
    'fields': {'content': 'Here is the reading.'},
    'file': ('notes.txt',
             (b'Photosynthesis converts light into chemical energy. '
              b'Chlorophyll absorbs light. Water and carbon dioxide become glucose and oxygen. '
              b'This process powers nearly all life on Earth.') * 3,
             'text/plain')})
api(f'/api/v1/chat-rooms/{slug}/send/', {'content': 'Can someone recap the key idea?'}, token=access)
api(f'/api/v1/chat-rooms/{slug}/send/', {'content': 'It is about converting light to energy.'}, token=access)
check('seed room + attachment', True)

errors = []
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    ctx = browser.new_context(viewport={'width': 1500, 'height': 950})
    page = ctx.new_page()
    page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
    page.on('pageerror', lambda e: errors.append(str(e)))

    page.goto(BASE + '/login/')
    page.evaluate(f"""() => {{
        localStorage.setItem('access_token', {access!r});
        localStorage.setItem('refresh_token', {refresh!r});
    }}""")
    page.goto(BASE + f'/chat/?room={slug}')
    page.wait_for_load_state('networkidle')
    page.wait_for_timeout(2500)

    check('chatApp mounted', page.locator(ROOT).count() > 0)

    # document summary
    sbtn = page.locator('button:has-text("✨ Summarize")')
    check('attachment summarize button', sbtn.count() > 0)
    if sbtn.count():
        sbtn.first.click()
        page.wait_for_selector('aside:has-text("Summary ·") .prose', timeout=120000)
    check('doc summary rendered',
          page.locator('aside:has-text("Summary ·") .prose').inner_text().strip() != '')

    # share to chat
    page.locator('aside button:has-text("Share to chat")').first.click()
    page.wait_for_timeout(2500)
    check('summary shared to chat',
          page.locator('#msgScroll:has-text("✨")').count() > 0)

    # regenerate
    page.locator('aside button:has-text("Regenerate")').first.click()
    page.wait_for_timeout(2000)
    check('regenerate kept panel open',
          page.locator('aside:has-text("Summary ·")').is_visible())

    # conversation summary (header ✨)
    page.locator('button[data-tip="Summarize conversation"]').first.click()
    page.wait_for_selector('aside:has-text("✨") .prose', timeout=120000)
    page.wait_for_timeout(500)
    check('conversation summary rendered', True)

    page.screenshot(path='shots/chat_summary.png')
    browser.close()

real = [e for e in errors if 'net::ERR' not in e and 'Failed to load resource' not in e]
check('no unexpected console errors', not real)
if real:
    print('console errors:', json.dumps(real[:10], indent=1))

print(f'\n{passed}/{passed + failed} checks passed')
sys.exit(0 if failed == 0 else 1)
```

- [ ] **Step 3: Run the smoke test**

Run: `BASE=http://localhost:8022 venv/Scripts/python.exe chat_summary_verify.py`
Expected: all checks PASS. (Fix any selector/wiring drift, e.g. confirm the `✨ Summarize` label and `data-tip="Summarize conversation"` match Task 5. Document summaries can take seconds on the live model — the waits allow up to 120s.)

- [ ] **Step 4: Regression**

Run each; all must stay green:
- `venv/Scripts/python.exe manage.py test apps.chat.tests --settings=config.settings.development` (89)
- `BASE=http://localhost:8022 venv/Scripts/python.exe chat_media_verify.py` (10/10)
- `BASE=http://localhost:8022 venv/Scripts/python.exe chat_power_verify.py` (12/12)
- `BASE=http://localhost:8022 venv/Scripts/python.exe page_sweep.py` (25/25)
- `venv/Scripts/python.exe manage.py check --settings=config.settings.development` (clean)

- [ ] **Step 5: Stop the throwaway server**

Stop the `:8022` process.

- [ ] **Step 6: Update memory**

In `chat_rich_media.md`, flip sub-project 3 to **DONE (2026-06-20)** with a paragraph (models/endpoints/service/panel + test counts + gotchas). Update the matching `MEMORY.md` index line. Mark sub-project 4 (ClamAV) as the only one remaining.

- [ ] **Step 7: Checkpoint**

Note: "Sub-project 3 complete — chat AI summaries shipped and verified."

---

## Self-Review

**Spec coverage:**
- Document summary (cached, regenerate) → Tasks 2, 3, 5. ✓
- Conversation (recent / since_read) → Tasks 4, 5. ✓
- Thread + selection → Tasks 4, 5. ✓
- Private panel + Share to chat → Task 5. ✓
- Markdown output (no JSON parse) → Task 1. ✓
- Cache documents only → Task 2/3 (`AttachmentSummary`); conversation never stored → Task 4. ✓
- Permissions any-member + throttle → Tasks 3/4 (`AISummaryThrottle`, `_require_visible`/`get_object`). ✓
- Error handling (503/400/404/429, empty) → Tasks 3/4 (server) + Task 5 (panel states). ✓
- Testing: service unit (Task 1), API (Tasks 3/4), smoke (Task 6), regression (Task 6). ✓

**Placeholder scan:** No TBD/TODO; every code step shows complete code. The frontend task notes (restart server; reuse `copyText`/`renderMarkdown`) are guidance alongside concrete code, not placeholders. ✓

**Type consistency:** `summarize_document(text, *, title, model)`, `summarize_conversation(messages, *, mode, model)`, `extract_document_text(path)`, `EmptySourceError`, `MAX_MESSAGES` used identically in service (Task 1), views (Tasks 3/4), and tests. Endpoint paths (`summarize-attachment`, `summarize`) and response keys (`summary/model/cached/mode/message_count`) match across views, tests, and frontend `runSummary`. `summarySource` shape (`{type:'doc'|'convo', …}`) consistent across methods. ✓
