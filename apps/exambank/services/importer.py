"""Importing past questions from outside the school.

There is deliberately no crawler. An administrator names ONE document they
are entitled to use, confirms that, and records why (licence / permission)
and who published it. The fetch then:

* only goes to a public https address (apps/core/outbound.py — checked when
  entered and re-resolved just before connecting, so DNS can't be swapped to
  a LAN address in between);
* honours the site's robots.txt for our user agent;
* never follows redirects (a redirect could point anywhere; the admin is
  told to use the final address);
* caps size and only accepts PDF / Word / image content types.

The fetched bytes then go through the same intake as an upload (virus scan,
duplicate check, private storage, background extraction).

import_json() takes a structured bank in the format of
apps/curriculum/data/national_exam_questions.json plus optional "y" (year):
{"WASSCE": {"Mathematics": [{"q", "o", "a", "e", "s", "y"}]}}.
"""
import io
import json
import logging
from typing import Dict
from urllib import robotparser
from urllib.parse import urlsplit, urlunsplit

import requests
from django.conf import settings
from django.core.exceptions import ValidationError

from apps.core.outbound import OutboundBlocked, resolved_block_reason, safe_request, validate_server_url

from ..models import EXAM_TYPES, ExamPaper, ExamQuestion
from . import pipeline

logger = logging.getLogger(__name__)

USER_AGENT = 'PassMarkExamBank/1.0 (+school past-paper importer)'
FETCH_TIMEOUT = (10, 60)
_CONTENT_TYPES = {
    'application/pdf': 'pdf',
    'application/vnd.openxmlformats-officedocument.wordprocessingml.document': 'docx',
    'image/png': 'png',
    'image/jpeg': 'jpg',
    'image/webp': 'webp',
}
MAX_JSON_ITEMS = 2000


class ImportRefused(Exception):
    def __init__(self, code, paper=None):
        super().__init__(code)
        self.code = code
        self.paper = paper


def _robots_allows(url: str) -> bool:
    parts = urlsplit(url)
    robots_url = urlunsplit((parts.scheme, parts.netloc, '/robots.txt', '', ''))
    try:
        resp = safe_request('GET', robots_url, timeout=(5, 10), allow_redirects=False,
                            headers={'User-Agent': USER_AGENT})
    except OutboundBlocked:
        raise ImportRefused('blocked_address')  # name now resolves somewhere private
    except requests.RequestException:
        return True  # no robots.txt reachable = no stated restriction
    if resp.status_code >= 400 or resp.status_code in (301, 302, 303, 307, 308):
        return True
    rp = robotparser.RobotFileParser()
    rp.parse(resp.text.splitlines())
    return rp.can_fetch(USER_AGENT, url)


def import_from_url(*, url: str, user, organization, meta: Dict) -> ExamPaper:
    if not meta.get('rights_confirmed'):
        raise ImportRefused('rights_not_confirmed')
    if not (meta.get('rights_note') or '').strip():
        raise ImportRefused('rights_note_required')
    try:
        url = validate_server_url(url)
    except ValidationError:
        raise ImportRefused('invalid_url')
    if urlsplit(url).scheme != 'https':
        raise ImportRefused('invalid_url')
    if resolved_block_reason(url):
        raise ImportRefused('blocked_address')
    if not _robots_allows(url):
        raise ImportRefused('robots_disallowed')

    cap = settings.EXAMBANK_UPLOAD_MAX_MB * 1024 * 1024
    try:
        # DNS-pinned: the address vetted here is the one connected to.
        with safe_request('GET', url, stream=True, timeout=FETCH_TIMEOUT, allow_redirects=False,
                          headers={'User-Agent': USER_AGENT}) as resp:
            if 300 <= resp.status_code < 400:
                raise ImportRefused('redirected')
            if resp.status_code != 200:
                raise ImportRefused('fetch_failed')
            ctype = (resp.headers.get('Content-Type') or '').split(';')[0].strip().lower()
            ext = _CONTENT_TYPES.get(ctype)
            if not ext:
                raise ImportRefused('unsupported_type')
            declared = resp.headers.get('Content-Length')
            if declared and declared.isdigit() and int(declared) > cap:
                raise ImportRefused('too_large')
            buf = io.BytesIO()
            for chunk in resp.iter_content(64 * 1024):
                buf.write(chunk)
                if buf.tell() > cap:
                    raise ImportRefused('too_large')
    except OutboundBlocked:
        raise ImportRefused('blocked_address')
    except requests.RequestException:
        raise ImportRefused('fetch_failed')

    name = urlsplit(url).path.rsplit('/', 1)[-1] or 'paper'
    if not name.lower().endswith('.' + ext):
        name = f'{name}.{ext}'
    meta = dict(meta, source_url=url)
    buf.seek(0)
    try:
        return pipeline.create_paper(fileobj=buf, filename=name, user=user, organization=organization,
                                     meta=meta, source_kind=ExamPaper.SOURCE_URL)
    except pipeline.IntakeError as exc:
        raise ImportRefused(exc.code, paper=exc.paper)


def import_json(*, data, user, organization, meta: Dict) -> Dict:
    """Import a structured question set. Questions land as drafts with
    origin 'imported' (authentic, from a named source) under one ExamPaper
    record that holds the attribution."""
    if not meta.get('rights_confirmed'):
        raise ImportRefused('rights_not_confirmed')
    if isinstance(data, (bytes, str)):
        try:
            data = json.loads(data)
        except (ValueError, UnicodeDecodeError):
            raise ImportRefused('invalid_json')
    if not isinstance(data, dict):
        raise ImportRefused('invalid_json')

    paper = ExamPaper.objects.create(
        organization=organization, uploaded_by=user, source_kind=ExamPaper.SOURCE_JSON,
        title=(meta.get('title') or 'Structured import')[:255],
        source_url=(meta.get('source_url') or '')[:1000],
        source_attribution=(meta.get('source_attribution') or '')[:255],
        rights_note=meta.get('rights_note') or '', rights_confirmed=True,
        status=ExamPaper.STATUS_EXTRACTED,
    )
    stats = {'found': 0, 'created': 0, 'duplicates': 0, 'near_duplicates': 0, 'invalid': 0}
    seen = 0
    for tier, subjects in data.items():
        if tier.startswith('_') or tier.upper() not in EXAM_TYPES or not isinstance(subjects, dict):
            continue
        for subject, items in subjects.items():
            for it in (items if isinstance(items, list) else []):
                seen += 1
                if seen > MAX_JSON_ITEMS:
                    break
                stats['found'] += 1
                try:
                    opts = [{'text': str(t), 'is_correct': i == int(it.get('a', -1))}
                            for i, t in enumerate(it.get('o') or [])]
                    year = int(it['y']) if str(it.get('y', '')).isdigit() else None
                except (TypeError, ValueError, AttributeError):
                    stats['invalid'] += 1
                    continue
                result = pipeline.add_question(
                    organization=organization, exam_type=tier.upper(), subject=subject,
                    stem=str(it.get('q', '')), options=opts, explanation=str(it.get('e', '')),
                    topic=str(it.get('s', ''))[:150], year=year, origin=ExamQuestion.ORIGIN_IMPORTED,
                    paper=paper, created_by=user,
                    source_label=(meta.get('source_attribution') or 'Imported')[:200]
                                 + (f' {year}' if year else ''),
                )
                if result['status'] == 'created':
                    stats['created'] += 1
                    if result['duplicate_of']:
                        stats['near_duplicates'] += 1
                elif result['status'] == 'duplicate':
                    stats['duplicates'] += 1
                else:
                    stats['invalid'] += 1
    paper.stats = stats
    subjects = {q.subject for q in paper.questions.all()[:50]}
    if len(subjects) == 1:
        paper.subject = subjects.pop()
    paper.save(update_fields=['stats', 'subject', 'updated_at'])
    return {'paper': paper, 'stats': stats}
