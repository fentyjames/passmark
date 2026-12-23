"""Shareable result certificates for timed exams.

* Only the student who sat a timed (mode='exam') sitting can issue its
  certificate, and only when the same rule as the PDF report allows it:
  a subscription, paid pack, access code, school membership or staff. Free
  trials and guest sittings do not get one.
* The certificate is a snapshot (name, exam, subject, score, grade, date) with
  a code `PM-XXXX-XXXX` in an unambiguous alphabet. The PDF carries a QR code
  pointing to the public page /verify/result/<code>/, which shows the snapshot
  and whether it is still valid, and nothing else about the student.
* Platform staff can revoke a certificate (misconduct, a mistaken score); the
  page then says so. Every revocation is a hash-chained audit row.
"""
import io
import secrets
from decimal import ROUND_HALF_UP, Decimal
from typing import Optional

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.translation import gettext_noop as _noop
from django.utils.translation import ngettext

from ..models import ExamPracticeAttempt, ExamSession, FullExamAttempt, ResultCertificate

ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'   # no 0/O/1/I/L


def _new_code() -> str:
    raw = ''.join(secrets.choice(ALPHABET) for _ in range(8))
    return f'PM-{raw[:4]}-{raw[4:]}'


def normalise_code(code: str) -> str:
    s = ''.join(ch for ch in str(code or '').upper() if ch.isalnum())
    if s.startswith('PM'):
        s = s[2:]
    if len(s) != 8 or any(ch not in ALPHABET for ch in s):
        return ''
    return f'PM-{s[:4]}-{s[4:]}'


def public_base() -> str:
    base = (getattr(settings, 'PASSMARK_PUBLIC_BASE_URL', '') or 'https://passmark.online').rstrip('/')
    return base


def verify_url(cert: ResultCertificate, base: Optional[str] = None) -> str:
    return f'{(base or public_base()).rstrip("/")}/verify/result/{cert.code}/'


def _eligible(attempt: ExamPracticeAttempt) -> bool:
    from .sessions import is_session_enrolled_or_paid
    s = ExamSession.objects.filter(attempt=attempt).select_related('user').first()
    if s is not None and s.full_exam_attempt_id:
        return False   # one paper of a full exam: the full exam's own certificate covers it (issue_full)
    if s is not None:
        return not s.visitor_id and is_session_enrolled_or_paid(s)
    return is_session_enrolled_or_paid(ExamSession(user=attempt.student, entitlement_source=''))


def issue(user, attempt_id) -> ResultCertificate:
    """Idempotent: a second call returns the existing certificate."""
    attempt = ExamPracticeAttempt.objects.filter(pk=attempt_id, student=user).select_related('student').first()
    if attempt is None:
        raise ValidationError('That result was not found.', code='not_found')
    existing = ResultCertificate.objects.filter(attempt=attempt).first()
    if existing is not None:
        return existing
    if attempt.mode != 'exam' or not attempt.total:
        raise ValidationError('Certificates are for timed exam results only.', code='cert_exam_only')
    if attempt.delete_requested_at:
        raise ValidationError('This result is waiting to be deleted.', code='cert_unavailable')
    name = _candidate_name(user)
    if not _eligible(attempt):
        raise PermissionDenied('cert_requires_plan')
    for _try in range(5):
        try:
            with transaction.atomic():
                return ResultCertificate.objects.create(
                    code=_new_code(), attempt=attempt, student=user, candidate_name=name,
                    exam_type=attempt.exam_type, subject=attempt.subject, correct=attempt.correct,
                    total=attempt.total, percentage=attempt.percentage, grade=attempt.grade or '',
                    sat_at=attempt.submitted_at)
        except IntegrityError:
            existing = ResultCertificate.objects.filter(attempt=attempt).first()
            if existing is not None:
                return existing
    raise ValidationError('Could not issue a certificate; try again.', code='cert_retry')


def _candidate_name(user) -> str:
    name = (user.get_full_name() or '').strip()
    if not name:
        raise ValidationError('Add your first and last name in your profile first; it is printed on the certificate.',
                              code='cert_name_required')
    return name[:150]


def issue_full(user, full_attempt_id) -> ResultCertificate:
    """Certificate for a whole full exam: only when the attempt is final and
    every paper was taken. Idempotent. A full exam is never on the free trial
    (services/full_exams.start), so no plan check is needed here. Snapshot:
    `correct` = combined marks rounded, `total` = the exam's total marks."""
    from utils.ids import parse_uuid

    from . import full_exams
    pk = parse_uuid(full_attempt_id)
    attempt = (FullExamAttempt.objects.filter(pk=pk, user=user).select_related('full_exam').first()
               if pk and getattr(user, 'is_authenticated', False) else None)
    if attempt is None:
        raise ValidationError('That result was not found.', code='not_found')
    existing = ResultCertificate.objects.filter(full_attempt=attempt).first()
    if existing is not None:
        return existing
    if attempt.status != FullExamAttempt.STATUS_FINAL:
        raise ValidationError(_noop('A certificate is issued once every answer has been marked.'), code='cert_not_final')
    if not full_exams.is_complete(attempt):
        raise ValidationError(_noop('Certificates are for full exams with every paper taken.'), code='cert_incomplete')
    name = _candidate_name(user)
    fe = attempt.full_exam
    for _try in range(5):
        try:
            with transaction.atomic():
                return ResultCertificate.objects.create(
                    code=_new_code(), full_attempt=attempt, student=user, candidate_name=name,
                    exam_type=fe.exam_type, subject=fe.subject,
                    correct=int(attempt.total_marks.quantize(Decimal('1'), ROUND_HALF_UP)),
                    total=int(attempt.max_marks.quantize(Decimal('1'), ROUND_HALF_UP)),
                    percentage=attempt.percentage, grade=attempt.grade or '',
                    sat_at=attempt.finished_at or attempt.started_at)
        except IntegrityError:
            existing = ResultCertificate.objects.filter(full_attempt=attempt).first()
            if existing is not None:
                return existing
    raise ValidationError('Could not issue a certificate; try again.', code='cert_retry')


def paper_count(cert: ResultCertificate) -> int:
    """Papers in the full exam a certificate covers (0 for a single paper)."""
    if not cert.full_attempt_id:
        return 0
    return cert.full_attempt.full_exam.papers.count()


def lookup(code: str) -> Optional[ResultCertificate]:
    code = normalise_code(code)
    if not code:
        return None
    return ResultCertificate.objects.filter(code=code).first()


def revoke(cert: ResultCertificate, *, actor, reason: str, request=None) -> ResultCertificate:
    from apps.accounts.audit_chain import record_admin_action
    from apps.accounts.permissions import is_platform_staff
    if not is_platform_staff(actor):
        raise PermissionDenied('Only platform staff can revoke a certificate.')
    reason = str(reason or '').strip()[:300]
    if not reason:
        raise ValidationError('Give a reason for revoking.', code='reason_required')
    if cert.revoked_at is None:
        cert.revoked_at = timezone.now()
        cert.revoked_by = actor
        cert.revoke_reason = reason
        cert.save(update_fields=['revoked_at', 'revoked_by', 'revoke_reason'])
        record_admin_action(actor, 'EXAM_CERTIFICATE_REVOKE', 'result_certificate', str(cert.pk),
                            extra={'code': cert.code, 'reason': reason}, request=request)
    return cert


def exam_label(code: str) -> str:
    from ..models import EXAM_TYPE_CHOICES
    return dict(EXAM_TYPE_CHOICES).get(code, code)


def certificate_pdf(cert: ResultCertificate, base: Optional[str] = None) -> bytes:
    from reportlab.graphics import renderPDF
    from reportlab.graphics.barcode.qr import QrCodeWidget
    from reportlab.graphics.shapes import Drawing
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.pdfgen import canvas

    from apps.core import pdf_theme as t
    from apps.core.pdf_branding import draw_logo, passmark_logo_path

    url = verify_url(cert, base)
    buf = io.BytesIO()
    w, h = landscape(A4)
    c = canvas.Canvas(buf, pagesize=(w, h))
    c.setTitle(f'PassMark certificate {cert.code}')
    c.setAuthor('PassMark Online')

    mid, text_w = w / 2, w - 60 * mm
    c.setStrokeColor(t.BRAND)
    c.setLineWidth(3)
    c.rect(10 * mm, 10 * mm, w - 20 * mm, h - 20 * mm)
    c.setStrokeColor(t.BORDER)
    c.setLineWidth(0.7)
    c.rect(13 * mm, 13 * mm, w - 26 * mm, h - 26 * mm)

    draw_logo(c, passmark_logo_path(), mid - 25 * mm, h - 39 * mm, 50 * mm, 20 * mm, 'center')
    c.setFillColor(t.BRAND)
    c.setFont(t.FONT_BOLD, 28)
    c.drawCentredString(mid, h - 54 * mm, 'Certificate of Result')
    c.setFillColor(t.MUTED)
    c.setFont(t.FONT, 11)
    c.drawCentredString(mid, h - 66 * mm, 'This certifies that')
    c.setFillColor(t.INK)
    t.draw_fit(c, mid, h - 80 * mm, cert.candidate_name, t.FONT_BOLD, 25, text_w, min_size=12, align='center')
    c.setStrokeColor(t.BRAND)
    c.setLineWidth(1)
    c.line(mid - 45 * mm, h - 85 * mm, mid + 45 * mm, h - 85 * mm)
    c.setFillColor(t.MUTED)
    c.setFont(t.FONT, 11)
    c.drawCentredString(mid, h - 94 * mm, 'completed a timed PassMark Online practice examination in')
    c.setFillColor(t.INK)
    t.draw_fit(c, mid, h - 104 * mm, f'{exam_label(cert.exam_type)} · {cert.subject}', t.FONT_BOLD, 15, text_w,
               min_size=9, align='center')

    sat = timezone.localtime(cert.sat_at)
    marks_label = 'MARKS' if cert.full_attempt_id else 'CORRECT ANSWERS'
    boxes = [('SCORE', f'{cert.percentage}%')] + ([('GRADE', cert.grade)] if cert.grade else [])
    boxes.append((marks_label, f'{cert.correct} of {cert.total}'))
    box_w, box_h, gap = 52 * mm, 21 * mm, 6 * mm
    x = mid - (len(boxes) * box_w + (len(boxes) - 1) * gap) / 2
    y = h - 133 * mm
    for label, value in boxes:
        c.setFillColor(t.ZEBRA)
        c.setStrokeColor(t.BORDER)
        c.setLineWidth(0.7)
        c.roundRect(x, y, box_w, box_h, 2 * mm, stroke=1, fill=1)
        c.setFillColor(t.MUTED)
        c.setFont(t.FONT_BOLD, 7.5)
        c.drawCentredString(x + box_w / 2, y + 15 * mm, label)
        c.setFillColor(t.BRAND)
        t.draw_fit(c, x + box_w / 2, y + 5.5 * mm, value, t.FONT_BOLD, 20, box_w - 8 * mm, min_size=10,
                   align='center')
        x += box_w + gap
    detail = f'Sat on {sat:%d %B %Y}'
    if cert.full_attempt_id:
        n = paper_count(cert)
        detail = ngettext('Full exam (%(n)s paper)', 'Full exam (%(n)s papers)', n) % {'n': n} + f' · {detail}'
    c.setFillColor(t.MUTED)
    c.setFont(t.FONT, 10)
    c.drawCentredString(mid, h - 142 * mm, detail)

    qr = QrCodeWidget(url)
    x0, y0, x1, y1 = qr.getBounds()
    size = 30 * mm
    d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
    d.add(qr)
    renderPDF.draw(d, c, w - 22 * mm - size, 22 * mm)
    left, foot_w = 22 * mm, w - 50 * mm - size
    c.setFillColor(t.INK)
    c.setFont(t.FONT_BOLD, 10)
    c.drawString(left, 34 * mm, f'Certificate no. {cert.code}')
    c.setFillColor(t.MUTED)
    t.draw_fit(c, left, 28 * mm, f'Verify at {url}', t.FONT, 8.5, foot_w, min_size=6)
    t.draw_fit(c, left, 23 * mm, 'A practice examination result issued by PassMark Online. It is not an official '
               'examination certificate.', t.FONT, 8.5, foot_w, min_size=6)
    c.showPage()
    c.save()
    return buf.getvalue()
