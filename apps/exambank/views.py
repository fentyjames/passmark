"""Exam bank API (/api/v1/exam-bank/) and the two server-rendered pages.

Management endpoints use apps/exambank/permissions.py; every queryset is
scoped by `visible_q` and every write re-checks `can_edit_row`, so an
institution never sees or changes another institution's rows. Students use
only `attempts` and `progress`, which are scoped to request.user.
"""
import os
import tempfile
import uuid

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Count, Q
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy as _l
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from apps.accounts.audit_chain import record_admin_action
from utils.pagination import StandardPagination
from utils.throttling import PaperViewPageThrottle, PaperViewThrottle

from . import permissions as perms
from .models import (DIFFICULTY_CHOICES, EXAM_TYPE_CHOICES, EXAM_TYPES, ExamBankJob, ExamPaper,
                     ExamPracticeAttempt, ExamQuestion, ExamSession)
from .serializers import (AssetSerializer, ExamBankJobSerializer, ExamPaperSerializer, ExamQuestionSerializer,
                          publish_blockers, publish_problems)
from .services import (ai_generation, ai_review, answers, diagrams, extraction, importer, jobs, page_render, parser,
                       pipeline, practice, question_exports, recovery, reports, simulation, template_specs)
from .services import categorize as cat
from .services import catalog as exam_catalog
from .services import sessions as exam_sessions
from .services import guest_quota
from .services.extraction import ocr_available
from .tasks import dispatch_processing


ERROR_MESSAGES = {
    'file_required': _l('Choose a file to upload.'),
    'unsupported_type': _l('Upload a PDF, Word (.docx) or image (PNG, JPG, WEBP) file.'),
    'empty_file': _l('That file is empty.'),
    'too_large': _l('That file is too large.'),
    'content_mismatch': _l("The file's contents don't match its type. Save it again as PDF, Word or an image."),
    'infected': _l('The virus scanner rejected this file. It was not saved.'),
    'scanner_unavailable': _l('Uploads are paused because the virus scanner is not reachable. Try again later.'),
    'duplicate_paper': _l('This exact file has already been uploaded.'),
    'duplicate_question': _l('This question is already in the bank.'),
    'national_forbidden': _l('Only platform administrators can add national content.'),
    'no_organization': _l('Your account is not linked to an institution, so there is nowhere to file this.'),
    'forbidden': _l('You can only change content that belongs to your institution.'),
    'publish_forbidden': _l('Your account can edit questions but not publish them. Ask an administrator.'),
    'no_file': _l('This paper has no stored file to process.'),
    'text_required': _l('Paste the text of the paper first.'),
    'set_exam_type_and_subject_first': _l('Set the exam type and subject of this paper first.'),
    'rights_not_confirmed': _l('Confirm that your school may use this material.'),
    'rights_note_required': _l('Say where the permission to use this material comes from.'),
    'invalid_url': _l('Enter a public https:// address of one document.'),
    'blocked_address': _l('That address is on a private network and cannot be used.'),
    'robots_disallowed': _l("That website's robots.txt asks automated tools not to download this page."),
    'redirected': _l('That address redirects elsewhere. Open it in a browser and use the final address.'),
    'fetch_failed': _l('The document could not be downloaded.'),
    'invalid_json': _l('That is not a valid question-set file.'),
    'invalid_bulk_request': _l('Choose up to 500 questions and an action.'),
    'exam_type_and_subject_required': _l('Choose an exam type and a subject.'),
    'ai_unavailable': _l("The local AI model isn't reachable right now. Nothing was saved; try again later."),
    'client_id_required': _l('The submission is missing its id.'),
    'invalid_tier': _l('Unknown exam.'),
    'tier_not_for_level': _l('This exam is not offered for your class level.'),
    'invalid_paper': _l('Unknown paper.'),
    'empty_paper': _l('That paper has no questions.'),
    'retake_not_allowed': _l('A retake needs a failed timed exam and an active subscription or access code '
                             'with attempts left.'),
    'too_few_answers': _l('Answer at least 20% of the questions before you finish the paper.'),
    'no_page': _l('That page of the original paper is not available.'),
    'verify_forbidden': _l('Your account can edit questions but not verify answers. Ask an administrator.'),
    'no_answer_to_accept': _l('There is no suggested answer to accept. Choose the answer yourself.'),
    'invalid_option': _l('Choose one of the options.'),
    'reason_required': _l('Say why the answer is wrong or doubtful.'),
    'already_verified': _l('This answer is already verified. Dispute it first to ask for a new suggestion.'),
    'unusable_reply': _l("The local AI model's reply could not be used. Try again or set the answer yourself."),
    'invalid_duplicate_decision': _l('Choose whether this is a duplicate.'),
    'diagram_required': _l('Upload an image or mark the area of the page that holds the diagram.'),
    'bad_crop': _l('Mark a larger area of the page.'),
    'unreadable_image': _l('The image could not be opened.'),
    'confirm_checked': _l('Confirm that you checked the suggested answer yourself before accepting it.'),
    'needs_diagram': _l('This question still needs its diagram. Cut it out of the original page or upload it first.'),
    'needs_transcription': _l('The text of this question must be checked against the paper first. Correct it, then clear the flag.'),
    'missing_map': _l('The map or figure this question needs is missing.'),
    'invalid_flags': _l('Choose a review flag to add or remove.'),
    'no_key_to_audit': _l('This question has no answer key to check yet.'),
    'provider_unavailable': _l('That AI model is not switched on. Choose another, or ask a super admin to turn it on in System configuration.'),
    'ai_disabled': _l('The AI tutor has been turned off by the administrator.'),
    'nothing_selected': _l('Choose at least one question (up to 500).'),
    'not_retryable': _l('Only a failed or cancelled job can be tried again.'),
    'too_many_attempts': _l('This job has been tried too many times. Start a new one.'),
    'already_running': _l('This paper is already being read.'),
    'nothing_to_simulate': _l("None of this paper's questions can be marked automatically yet. Give each one its options and correct answer first."),
    # Exam sessions (services/sessions.py)
    'invalid_kind': _l('Choose a practice set, a past paper or a mock exam.'),
    'invalid_mode': _l('Choose practice or a standard exam.'),
    'invalid_answers': _l('Those answers do not match the questions of this exam.'),
    'not_found': _l('That exam session was not found.'),
    'time_up': _l('Time is up. Your exam has been submitted.'),
    'session_closed': _l('This exam has already been submitted.'),
    'mock_closed': _l('This mock exam is not open now.'),
    'mock_exam_only': _l('A mock exam can only be sat as a standard exam.'),
    'review_practice_only': _l('A review of missed questions is always a practice sitting.'),
    'nothing_due': _l('Nothing is due for review in this subject right now.'),
    # Written sittings of a full exam (services/written.py)
    'text_too_long': _l('That answer is too long. Keep each answer under 10,000 characters.'),
    'section_limit': _l('You have already chosen as many questions as this section allows. Untick one first.'),
    'not_a_drawing_part': _l('A photo can only be added to a part that asks for a drawing or a table.'),
    'deadline_passed': _l('Time is up. Your paper was submitted with the answers saved before the deadline.'),
    'bad_image': _l('Upload a clear JPEG or PNG photo, no larger than the upload limit.'),
    'answer_locked': _l('You have already answered this practice question and seen its answer, so it cannot be changed.'),
    'verify_contact': _l('Confirm your phone number or email with a one-time code to use your free exam.'),
    'contact_in_use': _l('This phone number or email is already confirmed for another account.'),
    'visitor_not_verified': _l('Sign in, or confirm your phone number or email, to start an exam.'),
    'guest_daily_limit': _l("You have used all of today's guest practice papers. Practice opens again tomorrow, or ask your school to approve your account."),
    # Exam access (access_views.py, services/entitlements|visitors|access_codes|purchases)
    'practice_needs_sign_in': _l('Sign in to save practice sessions. You can still practise on this page without signing in.'),
    'free_used': _l('You have used your free exam. Use an access code, buy exam access or ask your school.'),
    'policy_none': _l('Your institution does not offer standard exams here. Use an access code or buy exam access.'),
    'policy_expired': _l("Your institution's exam access is not active at the moment."),
    'not_in_policy_scope': _l("This exam is not part of your institution's exam access."),
    'policy_exhausted': _l('You have sat all the exams your institution allows for this period.'),
    'grant_used': _l('That exam access has been used up.'),
    'invalid_name': _l('Enter your full name.'),
    'consent_required': _l('Agree to the privacy notice to continue.'),
    'invalid_contact': _l('Enter a valid phone number or email address.'),
    'contact_kind_not_allowed': _l('This kind of contact cannot be used here. Use the other one.'),
    'sms_unavailable': _l('Codes by SMS are not available on this server. Use an email address.'),
    'email_unavailable': _l('Codes by email are not available on this server. Use a phone number.'),
    'send_failed': _l('The code could not be sent. Try again later.'),
    'too_soon': _l('Please wait a minute before asking for another code.'),
    'rate_limited': _l('Too many codes requested. Please try again later.'),
    'code_invalid': _l('That code is not valid. Check it and try again.'),
    'code_locked': _l('Too many wrong codes. Ask for a new one.'),
    'code_throttled': _l('Too many wrong codes from this network. Wait a few minutes and try again.'),
    'code_already_used': _l('You have already used this code.'),
    'sign_in_required': _l('Sign in (a free account) to buy exam access.'),
    'purchase_off': _l('Exam access is not for sale at the moment.'),
    'invalid_exam_type': _l('Unknown exam.'),
    'too_many_subjects': _l('Choose up to 50 subjects.'),
    'invalid_number': _l('Enter a whole number in the allowed range.'),
    'expires_in_past': _l('The expiry date is in the past.'),
    'already_revoked': _l('This code is already revoked.'),
    'invalid_organization': _l('Unknown institution.'),
    'invalid_date': _l('Enter a valid date.'),
    'source_required': _l('An official time needs its source before it can be approved.'),
    'invalid_plan': _l('Choose a valid active subscription or exam package.'),
    'invalid_sale_price': _l('Enter a valid price with at most two decimal places.'),
    'price_below_minimum_sle': _l('Sierra Leone Leone (SLE) voucher sales must be at least SLE 2.00.'),
    'sales_requires_paid_code': _l('Sales accounts can only generate paid point-of-sale voucher cards.'),
    'invalid_sale_status': _l('Choose a valid voucher sale status.'),
    'cannot_sell_complimentary_code': _l('Complimentary free scholarship codes cannot be marked as sold.'),
    'paid_code_single_buyer_only': _l('Paid voucher cards must be single-buyer codes (not unlimited shared).'),
    'price_below_plan': _l('A voucher sold for a plan must be priced at or above that plan, in the plan currency.'),
    'sales_plan_required': _l('Sales accounts need a linked plan for anything beyond a single SLE starter exam pass.'),
    'sales_limit_exceeded': _l('Sales accounts can sell at most one exam attempt valid for 30 days without a linked plan.'),
    'price_below_list': _l('This card has a set price: sell it at or above that price, in its own currency.'),
    'invalid_sale_currency': _l('Choose a supported currency (SLE, NGN, GHS, USD, GBP, or EUR).'),
    'payment_method_required': _l('Choose the payment method used for this sale.'),
    'already_sold': _l('This voucher card has already been recorded as sold.'),
    'no_unsold_codes_selected': _l('Select at least one active unsold stock card to record a sale.'),
    'code_used_up': _l('This voucher code has already been redeemed and permanently deactivated.'),
    'code_deactivated': _l('This voucher code is currently paused.'),
    'code_expired': _l('This voucher code has expired.'),
    'already_active': _l('This voucher code is already active.'),
    'already_deactivated': _l('This voucher code is already paused.'),
    'codes_required': _l('Provide at least one newly generated voucher code to print.'),
    'codes_not_found': _l('None of those voucher codes matched your scope.'),
    'vouchers_need_new_codes': _l('Printable voucher cards can only be generated right after creating new codes.'),
    'codes_not_reprintable': _l('None of the selected codes can be printed from stock. Only unsold stock cards generated after stock printing was enabled can be reprinted.'),
    'code_ids_required': _l('Select at least one code.'),
    'no_stock_codes_selected': _l('None of the selected codes are unsold stock.'),
    'invalid_vendor': _l('Choose an active vendor.'),
    'not_your_vendor_stock': _l('This card was not handed to your vendor, so you cannot sell it.'),
    'invalid_buyer_email': _l('Enter a valid buyer email address.'),
    'code_not_sold': _l('Only sold codes have a receipt and can be sent to a buyer.'),
    'send_limit_reached': _l('This code has already been sent 5 times. Contact the buyer another way.'),
    'invalid_phone': _l('Enter a valid phone number, e.g. +232 76 123456.'),
    'buyer_contact_required': _l("Enter the buyer's phone number or email address."),
    'code_not_recoverable': _l('This code was created before codes could be re-sent, so it cannot be sent again.'),
    'delivery_unavailable': _l('The code could not be sent: SMS and email are not set up or both failed. Check System configuration and SMS settings.'),
    'too_many_to_send': _l('You can send at most 20 codes at once.'),
    'permission_denied': _l('You do not have permission to perform this action.'),
    'invalid_action': _l('Choose a valid batch action.'),
    'action_and_code_ids_required': _l('Select at least one code and a batch action.'),
    'invalid_expires_at': _l('Enter a valid future expiration date and time.'),
    'expires_before_start': _l('The expiration date must be after the activation date.'),
}


PAPER_CONTENT_TYPES = {
    'pdf': 'application/pdf',
    'docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
    'png': 'image/png',
    'jpg': 'image/jpeg',
    'jpeg': 'image/jpeg',
    'webp': 'image/webp',
}


def _err(code, http=status.HTTP_400_BAD_REQUEST, **extra):
    detail = str(ERROR_MESSAGES.get(code, code))
    return Response(dict({'detail': detail, 'error_type': code, 'status_code': http}, **extra), status=http)


def _bool(v):
    return str(v).lower() in ('1', 'true', 'on', 'yes')


def _paper_meta(data):
    meta = {}
    for key in ('title', 'paper_label', 'sitting', 'source_attribution', 'rights_note'):
        if data.get(key):
            meta[key] = str(data.get(key))[:2000]
    exam_type = str(data.get('exam_type') or '').upper()
    if exam_type in EXAM_TYPES:
        meta['exam_type'] = exam_type
    if data.get('subject'):
        meta['subject'] = cat.canonical_subject(str(data['subject']))
    try:
        year = int(data.get('year') or 0)
        if 1980 <= year <= 2100:
            meta['year'] = year
    except (TypeError, ValueError):
        pass
    meta['rights_confirmed'] = _bool(data.get('rights_confirmed'))
    return meta


# ── Management: papers ─────────────────────────────────────────────────

PAPER_ORDERINGS = {
    'newest': ('-created_at',),
    'subject': ('subject', '-year', 'paper_label', '-created_at'),
    'year': ('-year', 'subject', 'paper_label', '-created_at'),
}

class ExamPaperViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin,
                       mixins.DestroyModelMixin, viewsets.GenericViewSet):
    serializer_class = ExamPaperSerializer
    permission_classes = [IsAuthenticated, perms.CanManageExamBank]
    pagination_class = StandardPagination
    parser_classes = [MultiPartParser, FormParser, JSONParser]
    http_method_names = ['get', 'post', 'patch', 'delete', 'head', 'options']

    def get_queryset(self):
        qs = ExamPaper.objects.filter(perms.visible_q(self.request.user)).select_related('uploaded_by')
        p = self.request.query_params
        if p.get('status'):
            qs = qs.filter(status=p['status'])
        if p.get('exam_type'):
            qs = qs.filter(exam_type=p['exam_type'])
        if p.get('subject'):
            qs = qs.filter(subject=p['subject'])
        if p.get('year'):
            try:
                qs = qs.filter(year=int(p['year']))
            except (TypeError, ValueError):
                qs = qs.none()
        if p.get('q'):
            qs = qs.filter(Q(title__icontains=p['q']) | Q(subject__icontains=p['q'])
                           | Q(paper_label__icontains=p['q']) | Q(original_filename__icontains=p['q']))
        needs = p.get('needs')
        if needs == 'rights':          # WAEC/owner permission not recorded yet
            qs = qs.filter(rights_confirmed=False)
        elif needs == 'problem':       # failed or scanned pages without text
            qs = qs.filter(Q(status__in=[ExamPaper.STATUS_FAILED, ExamPaper.STATUS_NEEDS_OCR]) | ~Q(error_code=''))
        elif needs == 'empty':         # read, but no questions in the bank
            qs = qs.annotate(_nq=Count('questions')).filter(_nq=0)
        elif needs == 'drafts':        # questions still waiting for review
            qs = qs.filter(questions__status=ExamQuestion.STATUS_DRAFT).distinct()
        if self.action == 'list':
            order = PAPER_ORDERINGS.get(p.get('ordering') or '', ('-created_at', '-pk'))
            qs = qs.order_by(*order)
        return qs

    @action(detail=False, methods=['get'])
    def facets(self, request):
        """Subjects, years and exam types that occur in the papers this user can see."""
        qs = ExamPaper.objects.filter(perms.visible_q(request.user)).order_by()
        return Response({
            'subjects': sorted(s for s in qs.exclude(subject='').values_list('subject', flat=True).distinct()),
            'years': sorted((y for y in qs.exclude(year=None).values_list('year', flat=True).distinct()), reverse=True),
            'exam_types': sorted(e for e in qs.exclude(exam_type='').values_list('exam_type', flat=True).distinct()),
        })

    def paginate_queryset(self, queryset):
        page = super().paginate_queryset(queryset)
        rows = page if page is not None else list(queryset)
        counts = {}
        for r in (ExamQuestion.objects.filter(paper__in=[p.pk for p in rows])
                  .values('paper_id', 'status').annotate(n=Count('id'))):
            counts.setdefault(r['paper_id'], {})[r['status']] = r['n']
        for p in rows:
            p._counts = counts.get(p.pk, {})
        return page

    def _check_edit(self, paper):
        if not perms.can_edit_row(self.request.user, paper):
            return _err('forbidden', status.HTTP_403_FORBIDDEN)
        return None

    def create(self, request):
        upload = request.FILES.get('file')
        if not upload:
            return _err('file_required')
        try:
            org = perms.target_organization(request.user, _bool(request.data.get('national')))
        except PermissionError as exc:
            return _err(str(exc), status.HTTP_403_FORBIDDEN)
        meta = _paper_meta(request.data)
        if meta.get('rights_confirmed') and len(meta.get('rights_note', '').strip()) < 10:
            return _err('rights_note_required')
        try:
            paper = pipeline.create_paper(fileobj=upload, filename=upload.name, user=request.user,
                                          organization=org, meta=meta)
        except pipeline.IntakeError as exc:
            if exc.code == 'duplicate_paper':
                return _err(exc.code, status.HTTP_409_CONFLICT, paper=str(exc.paper.pk))
            return _err(exc.code, status.HTTP_503_SERVICE_UNAVAILABLE if exc.code == 'scanner_unavailable'
                        else status.HTTP_400_BAD_REQUEST)
        how = dispatch_processing(paper)
        paper.refresh_from_db()
        return Response(dict(ExamPaperSerializer(paper).data, processing=how), status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        paper = self.get_object()
        denied = self._check_edit(paper)
        if denied:
            return denied
        before = {'rights_confirmed': paper.rights_confirmed, 'rights_note': paper.rights_note}
        resp = super().partial_update(request, *args, **kwargs)
        paper.refresh_from_db()
        after = {'rights_confirmed': paper.rights_confirmed, 'rights_note': paper.rights_note}
        if resp.status_code == 200 and after != before:
            record_admin_action(request.user, 'EXAMBANK_RIGHTS_CHANGE', 'exam_paper', str(paper.pk),
                                before=before, after=after, request=request)
        return resp

    @action(detail=True, methods=['get'], url_path=r'page/(?P<number>\d+)')
    def page(self, request, pk=None, number=None):
        """One page of the stored original, as PNG, for reviewers checking a
        question, its diagram or its answer against the source. Rendered
        from the private file; same scoping as the paper."""
        paper = self.get_object()
        png = page_render.render_page(paper, int(number), dpi=page_render.VIEW_DPI)
        if png is None:
            return _err('no_page', status.HTTP_404_NOT_FOUND)
        resp = HttpResponse(png, content_type='image/png')
        resp['Cache-Control'] = 'private, no-store'
        resp['X-Content-Type-Options'] = 'nosniff'
        return resp

    @action(detail=True, methods=['get'], url_path='audit')
    def audit(self, request, pk=None):
        """Dry run: questions an earlier parse lost or left incomplete."""
        return Response(recovery.audit_paper(self.get_object()))

    @action(detail=True, methods=['post'], url_path='recover')
    def recover(self, request, pk=None):
        """Add the audit's recoverable questions as drafts (never edits,
        replaces or deletes an existing question)."""
        paper = self.get_object()
        denied = self._check_edit(paper)
        if denied:
            return denied
        result = recovery.recover_paper(paper, request.user)
        if result['created']:
            record_admin_action(request.user, 'EXAMBANK_RECOVER', 'exam_paper', str(paper.pk),
                                extra={'created': result['created']}, request=request)
        return Response({'created': result['created'], 'duplicates': result['duplicates'],
                         'audit': recovery.audit_paper(paper)})

    def destroy(self, request, *args, **kwargs):
        paper = self.get_object()
        denied = self._check_edit(paper)
        if denied:
            return denied
        delete_questions = _bool(request.query_params.get('with_questions'))
        removed = 0
        if delete_questions:
            removed, _x = ExamQuestion.objects.filter(paper=paper).exclude(
                status=ExamQuestion.STATUS_PUBLISHED).delete()
        record_admin_action(request.user, 'EXAMBANK_PAPER_DELETE', 'exam_paper', str(paper.pk),
                            before={'title': str(paper), 'status': paper.status},
                            extra={'draft_questions_deleted': removed}, request=request)
        if paper.file:
            paper.file.delete(save=False)
        for asset in paper.assets.all():
            if asset.questions.exists():
                continue  # still shown with a kept question
            asset.image.delete(save=False)
            asset.delete()
        paper.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'])
    def reprocess(self, request, pk=None):
        paper = self.get_object()
        denied = self._check_edit(paper)
        if denied:
            return denied
        if not paper.file:
            return _err('no_file')
        running = jobs.active_for_paper(paper)
        if running:   # a second click joins the read that is already going
            return Response({'job': ExamBankJobSerializer(running).data, 'paper': ExamPaperSerializer(paper).data})
        before = paper.status
        paper.status = ExamPaper.STATUS_QUEUED
        paper.save(update_fields=['status', 'updated_at'])
        job = jobs.create(ExamBankJob.KIND_READ_PAPER, user=request.user, organization=paper.organization,
                          paper=paper, params={'paper_status_before': before})
        paper.refresh_from_db()
        return Response({'job': ExamBankJobSerializer(job).data, 'paper': ExamPaperSerializer(paper).data},
                        status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=['post'])
    def reparse(self, request, pk=None):
        """Parse text the reviewer pasted (scanned paper without OCR)."""
        paper = self.get_object()
        denied = self._check_edit(paper)
        if denied:
            return denied
        text = str(request.data.get('text') or '')
        if not text.strip():
            return _err('text_required')
        if len(text) > 500_000:
            return _err('too_large')
        if not paper.exam_type or not paper.subject:
            return _err('set_exam_type_and_subject_first')
        pipeline.reparse_paper(paper, text)
        return Response(ExamPaperSerializer(paper).data)

    @action(detail=True, methods=['get'])
    def assets(self, request, pk=None):
        paper = self.get_object()
        return Response(AssetSerializer(paper.assets.all(), many=True).data)

    @action(detail=True, methods=['get'])
    def text(self, request, pk=None):
        paper = self.get_object()
        return Response({'text': paper.extracted_text})

    @action(detail=True, methods=['get'], url_path='file')
    def file(self, request, pk=None):
        """The stored source document, for the reviewer's preview (inline)
        or download (?download=1). Same scoping as the paper itself; the
        type was checked by extension + magic bytes and scanned on intake."""
        paper = self.get_object()
        if not paper.file:
            return _err('no_file', status.HTTP_404_NOT_FOUND)
        try:
            fh = paper.file.open('rb')
        except (FileNotFoundError, OSError):
            return _err('no_file', status.HTTP_404_NOT_FOUND)
        ext = paper.file_ext or paper.file.name.rsplit('.', 1)[-1].lower()
        resp = FileResponse(fh, content_type=PAPER_CONTENT_TYPES.get(ext, 'application/octet-stream'),
                            as_attachment=_bool(request.query_params.get('download')),
                            filename=paper.original_filename or f'paper.{ext}')
        resp['X-Content-Type-Options'] = 'nosniff'
        resp['Cache-Control'] = 'private, no-store'
        return resp

    @action(detail=True, methods=['get', 'post'])
    def simulate(self, request, pk=None):
        """Reviewer's dry-run mock exam of this paper. GET = the paper without
        answers; POST {answers: [{id, choice: option index}]} = server-graded
        result with the key. Never stored (services/simulation.py)."""
        paper = self.get_object()
        published_only = _bool(request.query_params.get('published') or request.data.get('published'))
        if request.method == 'GET':
            data = simulation.build(paper, published_only=published_only)
            if not data['items']:
                return _err('nothing_to_simulate' if data['excluded'] else 'empty_paper',
                            excluded=data['excluded'])
            return Response(data)
        answers = request.data.get('answers')
        result = simulation.grade(paper, answers if isinstance(answers, list) else [],
                                  published_only=published_only)
        if not result['total']:
            return _err('nothing_to_simulate')
        return Response(result)

    @action(detail=False, methods=['post'], url_path='import-url')
    def import_url(self, request):
        try:
            org = perms.target_organization(request.user, _bool(request.data.get('national')))
        except PermissionError as exc:
            return _err(str(exc), status.HTTP_403_FORBIDDEN)
        try:
            paper = importer.import_from_url(url=str(request.data.get('url') or ''), user=request.user,
                                             organization=org, meta=_paper_meta(request.data))
        except importer.ImportRefused as exc:
            if exc.code == 'duplicate_paper' and exc.paper:
                return _err(exc.code, status.HTTP_409_CONFLICT, paper=str(exc.paper.pk))
            return _err(exc.code)
        record_admin_action(request.user, 'EXAMBANK_URL_IMPORT', 'exam_paper', str(paper.pk),
                            after={'source_url': paper.source_url, 'attribution': paper.source_attribution},
                            request=request)
        how = dispatch_processing(paper)
        paper.refresh_from_db()
        return Response(dict(ExamPaperSerializer(paper).data, processing=how), status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'], url_path='import-json')
    def import_json(self, request):
        try:
            org = perms.target_organization(request.user, _bool(request.data.get('national')))
        except PermissionError as exc:
            return _err(str(exc), status.HTTP_403_FORBIDDEN)
        upload = request.FILES.get('file')
        data = upload.read(5 * 1024 * 1024 + 1) if upload else request.data.get('data')
        if upload and len(data) > 5 * 1024 * 1024:
            return _err('too_large')
        meta = _paper_meta(request.data)
        meta['source_url'] = str(request.data.get('source_url') or '')[:1000]
        try:
            result = importer.import_json(data=data, user=request.user, organization=org, meta=meta)
        except importer.ImportRefused as exc:
            return _err(exc.code)
        return Response({'paper': ExamPaperSerializer(result['paper']).data, 'stats': result['stats']},
                        status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'], url_path='upload-batch')
    def upload_batch(self, request):
        files = request.FILES.getlist('files') or request.FILES.getlist('file')
        if not files:
            return _err('file_required')
        try:
            org = perms.target_organization(request.user, _bool(request.data.get('national')))
        except PermissionError as exc:
            return _err(str(exc), status.HTTP_403_FORBIDDEN)
        meta = _paper_meta(request.data)
        if meta.get('rights_confirmed') and len(meta.get('rights_note', '').strip()) < 10:
            return _err('rights_note_required')
        result = pipeline.process_batch_upload(files, request.user, org, meta)
        return Response(result, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['get'], url_path='history')
    def history(self, request):
        qs = ExamPaper.objects.filter(perms.visible_q(request.user)).order_by('-created_at', '-id')[:20]
        papers = list(qs)
        counts = {}
        for r in (ExamQuestion.objects.filter(paper__in=[p.pk for p in papers])
                  .values('paper_id', 'status').annotate(n=Count('id'))):
            counts.setdefault(r['paper_id'], {})[r['status']] = r['n']
        data = [
            {
                'id': str(p.pk),
                'original_filename': p.original_filename,
                'file_ext': p.file_ext,
                'file_size': p.file_size,
                'status': p.status,
                'error_code': p.error_code,
                'created_at': p.created_at,
                'exam_type': p.exam_type,
                'subject': p.subject,
                'year': p.year,
                'paper_label': p.paper_label,
                'question_counts': counts.get(p.pk, {}),
            }
            for p in papers
        ]
        return Response(data)

    @action(detail=False, methods=['post'], url_path='stage-preview')
    def stage_preview(self, request):
        upload = request.FILES.get('file')
        if not upload:
            return _err('file_required')
        filename = getattr(upload, 'name', '') or 'document'
        ext = filename.rsplit('.', 1)[-1].lower() if '.' in filename else ''
        if ext not in settings.EXAMBANK_UPLOAD_EXTENSIONS:
            return _err('unsupported_type')

        with tempfile.NamedTemporaryFile(suffix=f'.{ext}', delete=False) as tmp:
            for chunk in upload.chunks():
                tmp.write(chunk)
            tmp_path = tmp.name

        try:
            extraction_res = extraction.extract(tmp_path, ext)
        except extraction.ExtractionError as exc:
            return _err(exc.code)
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

        all_text = extraction.clean_text('\n\f\n'.join(extraction_res.pages))
        detected = cat.detect_paper_meta(all_text, filename)
        user_meta = _paper_meta(request.data)

        paper_meta = {
            'exam_type': user_meta.get('exam_type') or detected.get('exam_type') or '',
            'subject': user_meta.get('subject') or detected.get('subject') or '',
            'year': user_meta.get('year') or detected.get('year') or None,
            'paper_label': user_meta.get('paper_label') or '',
        }

        items = []
        if getattr(extraction_res, 'structured_items', None):
            for i, sq in enumerate(extraction_res.structured_items):
                items.append({
                    'temp_id': str(uuid.uuid4()),
                    'question_number': sq.get('question_number') or (i + 1),
                    'stem': sq.get('stem') or '',
                    'question_type': sq.get('question_type') or 'objective',
                    'options': sq.get('options') or [],
                    'correct_answer': sq.get('correct_answer') or '',
                    'explanation': sq.get('explanation') or '',
                    'topic': sq.get('topic') or '',
                    'subtopic': sq.get('subtopic') or '',
                    'source': sq.get('source') or '',
                    'batch_id': sq.get('batch_id') or '',
                })
            first_item = extraction_res.structured_items[0]
            if not paper_meta['exam_type'] and first_item.get('exam_type'):
                paper_meta['exam_type'] = str(first_item['exam_type']).upper()
            if not paper_meta['subject'] and first_item.get('subject'):
                paper_meta['subject'] = first_item['subject']
            if not paper_meta['year'] and str(first_item.get('year', '')).isdigit():
                paper_meta['year'] = int(first_item['year'])
            if not paper_meta['paper_label'] and first_item.get('paper_number'):
                paper_meta['paper_label'] = first_item['paper_number']
        else:
            parsed = parser.parse_paper(extraction_res.pages)
            questions = parsed['questions']
            for i, q in enumerate(questions):
                q_type = getattr(q, 'question_type', '') or cat.detect_question_type(q.stem, q.options)
                corr = getattr(q, 'correct_answer', '') or getattr(q, 'answer_letter', '') or ''
                exp = getattr(q, 'explanation', '') or ''
                items.append({
                    'temp_id': str(uuid.uuid4()),
                    'question_number': i + 1,
                    'stem': q.stem,
                    'question_type': q_type,
                    'options': q.options,
                    'correct_answer': corr,
                    'explanation': exp,
                    'topic': getattr(q, 'topic', ''),
                    'subtopic': getattr(q, 'subtopic', ''),
                })

        return Response({
            'filename': filename,
            'paper_meta': paper_meta,
            'questions_count': len(items),
            'questions': items,
        })

    @action(detail=False, methods=['post'], url_path='commit-staged')
    def commit_staged(self, request):
        raw_meta = request.data.get('paper_meta') or {}
        questions_data = request.data.get('questions') or []
        try:
            org = perms.target_organization(
                request.user,
                _bool(request.data.get('national') or raw_meta.get('national'))
            )
        except PermissionError as exc:
            return _err(str(exc), status.HTTP_403_FORBIDDEN)

        combined_meta = dict(request.data)
        combined_meta.update(raw_meta)
        meta = _paper_meta(combined_meta)

        exam_type = meta.get('exam_type') or ''
        subject = meta.get('subject') or ''
        if not exam_type or not subject:
            return _err('exam_type_and_subject_required')

        paper = ExamPaper(
            organization=org,
            uploaded_by=request.user,
            source_kind=ExamPaper.SOURCE_UPLOAD,
            original_filename=str(combined_meta.get('filename') or combined_meta.get('original_filename') or 'staged_paper')[:255],
            file_ext=str(combined_meta.get('file_ext') or '')[:10],
            status=ExamPaper.STATUS_EXTRACTED,
            exam_type=exam_type,
            subject=subject,
            year=meta.get('year'),
            paper_label=str(meta.get('paper_label') or '')[:100],
            title=str(meta.get('title') or f"{exam_type} {subject} {meta.get('year') or ''}".strip())[:255],
            sitting=str(meta.get('sitting') or '')[:16],
            source_attribution=str(meta.get('source_attribution') or '')[:255],
            rights_note=str(meta.get('rights_note') or '')[:2000],
            rights_confirmed=bool(meta.get('rights_confirmed')),
            processed_at=timezone.now(),
        )
        paper.save()

        count = 0
        for i, item in enumerate(questions_data):
            stem = str(item.get('stem') or '').strip()
            if not stem:
                continue
            options = item.get('options') or []
            q_num = item.get('question_number') or (i + 1)
            res = pipeline.add_question(
                organization=org,
                exam_type=exam_type,
                subject=subject,
                stem=stem,
                options=options,
                question_type=str(item.get('question_type') or ''),
                correct_answer=str(item.get('correct_answer') or ''),
                explanation=str(item.get('explanation') or ''),
                instructions=str(item.get('instructions') or ''),
                topic=str(item.get('topic') or ''),
                subtopic=str(item.get('subtopic') or ''),
                year=paper.year,
                paper=paper,
                question_number=q_num,
                created_by=request.user,
            )
            if res.get('status') == 'created':
                q = res['question']
                if item.get('answer_verified') or item.get('is_verified') or item.get('verified'):
                    q.answer_status = ExamQuestion.ANSWER_VERIFIED
                    q.answer_verified_by = request.user
                    q.answer_verified_at = timezone.now()
                    q.save(update_fields=['answer_status', 'answer_verified_by', 'answer_verified_at'])
                count += 1

        record_admin_action(
            request.user,
            'EXAMBANK_COMMIT_STAGED',
            'exam_paper',
            str(paper.pk),
            extra={'created_questions': count},
            request=request,
        )

        return Response(
            {
                'success': True,
                'paper_id': str(paper.pk),
                'created_questions': count,
            },
            status=status.HTTP_201_CREATED,
        )


# ── Management: questions ──────────────────────────────────────────────

class ExamQuestionViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin,
                          mixins.DestroyModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    serializer_class = ExamQuestionSerializer
    permission_classes = [IsAuthenticated, perms.CanManageExamBank]
    pagination_class = StandardPagination
    http_method_names = ['get', 'post', 'patch', 'delete', 'head', 'options']

    def get_queryset(self):
        qs = (ExamQuestion.objects.filter(perms.visible_q(self.request.user))
              .select_related('paper', 'diagram', 'duplicate_of'))
        p = self.request.query_params
        for key in ('status', 'exam_type', 'origin', 'question_type', 'difficulty'):
            if p.get(key):
                qs = qs.filter(**{key: p[key]})
        if p.get('subject'):
            qs = qs.filter(subject__iexact=p['subject'])
        if p.get('topic'):
            qs = qs.filter(topic__iexact=p['topic'])
        if p.get('year'):
            qs = qs.filter(year=p['year']) if str(p['year']).isdigit() else qs.none()
        if p.get('paper'):
            # A malformed id would raise a DB ValidationError (500); treat it as no match.
            qs = qs.filter(paper_id=p['paper']) if _is_uuid(p['paper']) else qs.none()
        if _bool(p.get('duplicates')):
            qs = qs.filter(duplicate_of__isnull=False, duplicate_review='')
        if p.get('answer_status') in {c[0] for c in ExamQuestion.ANSWER_STATUS_CHOICES}:
            qs = qs.filter(answer_status=p['answer_status'])
        if _bool(p.get('uncategorised')):
            qs = qs.filter(topic='')
        flag = p.get('flag')
        if flag == 'any':
            qs = qs.exclude(review_flags=[])
        elif flag in answers.FLAGS:
            # JSON text match works on SQLite and Postgres alike; flag codes are
            # whole quoted words, so '"needs_diagram"' can't match another flag.
            qs = qs.filter(review_flags__icontains=f'"{flag}"')
        if p.get('q'):
            qs = qs.filter(stem__icontains=p['q'])
        order = p.get('ordering')
        if order in ('created_at', '-created_at', 'question_number', 'category_confidence'):
            # pk tie-break: equal sort keys must not repeat/skip rows across pages.
            qs = qs.order_by(order, 'pk')
        return qs

    def _check_edit(self, q):
        if not perms.can_edit_row(self.request.user, q):
            return _err('forbidden', status.HTTP_403_FORBIDDEN)
        return None

    @action(detail=False, methods=['get'], url_path='export-preview')
    def export_preview(self, request):
        if not (request.user.is_superuser or getattr(request.user, 'role', '') == 'superadmin'):
            return _err('forbidden', status.HTTP_403_FORBIDDEN)
        try:
            qs = question_exports.build_export_queryset(request.user, request.query_params)
        except PermissionDenied:
            return _err('forbidden', status.HTTP_403_FORBIDDEN)
        total = qs.count()
        preview = [
            {
                'id': str(q.pk),
                'exam_type': q.exam_type,
                'subject': q.subject,
                'year': q.year,
                'question_number': q.question_number,
                'stem_snippet': (q.stem[:110] + '...') if len(q.stem) > 110 else q.stem,
                'question_type': q.question_type,
                'topic': q.topic,
                'subtopic': q.subtopic,
                'options_count': len(q.options or []),
                'has_explanation': bool(q.explanation),
            }
            for q in qs[:50]
        ]
        return Response({'total_matching': total, 'preview': preview})

    @action(detail=False, methods=['get', 'post'], url_path='export')
    def export_questions(self, request):
        if not (request.user.is_superuser or getattr(request.user, 'role', '') == 'superadmin'):
            return _err('forbidden', status.HTTP_403_FORBIDDEN)
        data = request.data if request.method == 'POST' else request.query_params
        fmt = str(data.get('format') or request.query_params.get('format') or 'pdf').lower()
        filters = dict(data.get('filters') or request.query_params)
        if data.get('selected_ids'):
            filters['ids'] = data['selected_ids']
        try:
            qs = question_exports.build_export_queryset(request.user, filters)
        except PermissionDenied:
            return _err('forbidden', status.HTTP_403_FORBIDDEN)

        ts = timezone.localtime().strftime('%Y%m%d_%H%M%S')
        if fmt == 'csv':
            content = question_exports.export_questions_csv(qs)
            resp = HttpResponse(content, content_type='text/csv; charset=utf-8')
            resp['Content-Disposition'] = f'attachment; filename="passmark_exam_questions_{ts}.csv"'
            return resp
        elif fmt in ('xlsx', 'excel'):
            content = question_exports.export_questions_xlsx(qs, title='PassMark Exam Questions')
            resp = HttpResponse(content, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
            resp['Content-Disposition'] = f'attachment; filename="passmark_exam_questions_{ts}.xlsx"'
            return resp
        elif fmt == 'json':
            content = question_exports.export_questions_json(qs).encode('utf-8')
            resp = HttpResponse(content, content_type='application/json; charset=utf-8')
            resp['Content-Disposition'] = f'attachment; filename="passmark_exam_questions_{ts}.json"'
            return resp
        else:
            content = question_exports.export_questions_pdf(qs, title='PassMark Exam Questions', actor=request.user)
            resp = HttpResponse(content, content_type='application/pdf')
            resp['Content-Disposition'] = f'attachment; filename="passmark_exam_questions_{ts}.pdf"'
            return resp

    def create(self, request, *args, **kwargs):
        """A teacher typing a question in by hand (origin=teacher, draft)."""
        ser = self.get_serializer(data=request.data)
        ser.is_valid(raise_exception=True)
        try:
            org = perms.target_organization(request.user, _bool(request.data.get('national')))
        except PermissionError as exc:
            return _err(str(exc), status.HTTP_403_FORBIDDEN)
        d = ser.validated_data
        result = pipeline.add_question(
            organization=org, exam_type=d['exam_type'], subject=d['subject'], stem=d['stem'],
            options=d.get('options') or [], question_type=d.get('question_type', ''),
            correct_answer=d.get('correct_answer', ''), explanation=d.get('explanation', ''),
            instructions=d.get('instructions', ''), topic=d.get('topic', ''), subtopic=d.get('subtopic', ''),
            year=d.get('year'), difficulty=d.get('difficulty', ''), origin=ExamQuestion.ORIGIN_TEACHER,
            created_by=request.user, source_label=_('Teacher question'),
        )
        if result['status'] == 'duplicate':
            return _err('duplicate_question', status.HTTP_409_CONFLICT, duplicate_of=str(result['duplicate_of'].pk))
        return Response(ExamQuestionSerializer(result['question']).data, status=status.HTTP_201_CREATED)

    def partial_update(self, request, *args, **kwargs):
        q = self.get_object()
        denied = self._check_edit(q)
        if denied:
            return denied
        before_key = answers.answer_key(q)
        ser = self.get_serializer(q, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        obj = ser.save()
        answers.mark_reviewed_edit(obj, before_key)
        from .services import dedupe
        new_hash = dedupe.content_hash(obj.stem, obj.options)
        if new_hash != obj.content_hash:
            clash = dedupe.find_exact(new_hash, obj.organization_id, exclude_id=obj.pk)
            obj.content_hash = new_hash
            obj.duplicate_of = clash or obj.duplicate_of
            obj.save(update_fields=['content_hash', 'duplicate_of'])
        if obj.status == ExamQuestion.STATUS_PUBLISHED and publish_problems(obj):
            # An edit that breaks a published item takes it off the student pool.
            obj.status = ExamQuestion.STATUS_DRAFT
            obj.save(update_fields=['status'])
        return Response(ExamQuestionSerializer(obj).data)

    def destroy(self, request, *args, **kwargs):
        q = self.get_object()
        denied = self._check_edit(q)
        if denied:
            return denied
        record_admin_action(request.user, 'EXAMBANK_QUESTION_DELETE', 'exam_question', str(q.pk),
                            before={'stem': q.stem[:200], 'status': q.status, 'origin': q.origin},
                            request=request)
        q.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    def _set_status(self, request, rows, new_status, reason=''):
        user = request.user
        if new_status in (ExamQuestion.STATUS_PUBLISHED, ExamQuestion.STATUS_REJECTED) and not perms.can_publish(user):
            return _err('publish_forbidden', status.HTTP_403_FORBIDDEN)
        done, skipped = [], []
        now = timezone.now()
        for q in rows:
            if not perms.can_edit_row(user, q):
                skipped.append({'id': str(q.pk), 'reason': 'forbidden'})
                continue
            was = q.status
            if new_status in (ExamQuestion.STATUS_PUBLISHED, ExamQuestion.STATUS_APPROVED):
                problems = publish_blockers(q) if new_status == ExamQuestion.STATUS_PUBLISHED else publish_problems(q)
                if problems:
                    skipped.append({'id': str(q.pk), 'reason': problems[0]})
                    continue
            q.status = new_status
            q.reviewed_by = user
            q.reviewed_at = now
            if new_status == ExamQuestion.STATUS_PUBLISHED:
                q.published_at = now
                answers.verify_on_publish(q, user, now)
            answers.log_history(q, user, new_status, from_status=was, note=reason[:500])
            q.save(update_fields=['status', 'reviewed_by', 'reviewed_at', 'published_at', 'updated_at',
                                  'answer_status', 'answer_source', 'answer_verified_by', 'answer_verified_at',
                                  'review_history'])
            done.append(str(q.pk))
        if done and new_status in (ExamQuestion.STATUS_PUBLISHED, ExamQuestion.STATUS_REJECTED):
            record_admin_action(user, f'EXAMBANK_{new_status.upper()}', 'exam_question',
                                done[0] if len(done) == 1 else '', after={'status': new_status},
                                reason=reason[:500], extra={'question_ids': done[:500], 'count': len(done)},
                                request=request)
        return Response({'updated': done, 'skipped': skipped})

    @action(detail=True, methods=['post'])
    def publish(self, request, pk=None):
        return self._set_status(request, [self.get_object()], ExamQuestion.STATUS_PUBLISHED)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        return self._set_status(request, [self.get_object()], ExamQuestion.STATUS_APPROVED)

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        return self._set_status(request, [self.get_object()], ExamQuestion.STATUS_REJECTED,
                                str(request.data.get('reason') or ''))

    @action(detail=True, methods=['post'])
    def unpublish(self, request, pk=None):
        q = self.get_object()
        if not perms.can_publish(request.user):
            return _err('publish_forbidden', status.HTTP_403_FORBIDDEN)
        return self._set_status(request, [q], ExamQuestion.STATUS_DRAFT)

    # ── Answer verification (services/answers.py) ──────────────────────

    def _ai_job(self, request, rows, kind):
        provider = str(request.data.get('provider') or answers.PROVIDER_AUTO)
        if not answers.provider_order(provider):
            return _err('provider_unavailable')
        ids = [str(q.pk) for q in rows if perms.can_edit_row(request.user, q)]
        if not ids:
            return _err('nothing_selected')
        job = jobs.create(kind, user=request.user, organization=request.user.organization,
                          params={'ids': ids, 'provider': provider})
        return Response({'job': ExamBankJobSerializer(job).data}, status=status.HTTP_202_ACCEPTED)

    @action(detail=True, methods=['post'], url_path='suggest-answer')
    def suggest_answer(self, request, pk=None):
        """Queue a suggested answer for one question (returns 202 {job}; the
        page polls jobs/<id>/). Stored as a suggestion only; it never becomes
        the key without accept-answer. Covered by the AI off switch (_AI_WORK)."""
        q = self.get_object()
        denied = self._check_edit(q)
        if denied:
            return denied
        if q.answer_status == ExamQuestion.ANSWER_VERIFIED:
            return _err('already_verified', status.HTTP_409_CONFLICT)
        held = [f for f in (q.review_flags or []) if f in answers.AI_SKIP_FLAGS]
        if held:
            return _err(held[0], status.HTTP_409_CONFLICT)
        return self._ai_job(request, [q], ExamBankJob.KIND_SUGGEST)

    @action(detail=False, methods=['post'], url_path='ai-answers')
    def ai_answers(self, request):
        """{ids: [...], mode: 'suggest' | 'audit', provider: 'auto' | 'ollama' |
        'online' | 'openai' | 'anthropic' | 'gemini'} -> 202 {job}. 'audit' asks
        for an independent second opinion on items that already have a key
        (published ones included); it never changes the key or the status."""
        ids = request.data.get('ids') or []
        if not isinstance(ids, list) or not ids or len(ids) > jobs.MAX_IDS:
            return _err('nothing_selected')
        kind = {'suggest': ExamBankJob.KIND_SUGGEST, 'audit': ExamBankJob.KIND_AUDIT}.get(request.data.get('mode'))
        if not kind:
            return _err('nothing_selected')
        rows = list(self.get_queryset().filter(pk__in=[str(i) for i in ids if _is_uuid(i)]))
        return self._ai_job(request, rows, kind)

    @action(detail=False, methods=['post'], url_path='ai-review')
    def ai_review(self, request):
        """{ids: [...], provider: 'auto' | 'anthropic' | 'gemini' | 'openai' | 'ollama', all_in_queue: bool}
        -> 202 {job}. Automated AI review across stem clarity, key correctness,
        distractors, and syllabus fit. Supports batch-reviewing the entire queue."""
        ids = request.data.get('ids') or []
        all_in_queue = bool(request.data.get('all_in_queue'))
        if all_in_queue and not ids:
            qs = self.filter_queryset(self.get_queryset())
            # Target draft / unreviewed questions in the queue
            if not request.query_params.get('status'):
                qs = qs.filter(status__in=[ExamQuestion.STATUS_DRAFT, ExamQuestion.STATUS_APPROVED])
            ids = list(qs.values_list('pk', flat=True)[:jobs.MAX_IDS])

        if not isinstance(ids, list) or not ids:
            return _err('nothing_selected')
        if len(ids) > jobs.MAX_IDS:
            ids = ids[:jobs.MAX_IDS]

        rows = list(self.get_queryset().filter(pk__in=[str(i) for i in ids if _is_uuid(i)]))
        return self._ai_job(request, rows, ExamBankJob.KIND_AI_REVIEW)

    @action(detail=True, methods=['post'], url_path='ai-review-single')
    def ai_review_single(self, request, pk=None):
        """Run an immediate AI review on one question."""
        q = self.get_object()
        denied = self._check_edit(q)
        if denied:
            return denied
        provider = str(request.data.get('provider') or answers.PROVIDER_AUTO)
        res = ai_review.review_question(q, provider=provider, user=request.user)
        if not res['ok']:
            return _err(res['code'])
        q.refresh_from_db()
        return Response(ExamQuestionSerializer(q).data)

    @action(detail=False, methods=['post'], url_path='publish-ai-approved')
    def publish_ai_approved(self, request):
        """Publish all questions that passed AI review (verdict='approved').
        Requires publish permissions."""
        if not perms.can_publish(request.user):
            return _err('publish_forbidden', status.HTTP_403_FORBIDDEN)
        ids = request.data.get('ids')
        if ids and isinstance(ids, list):
            rows = list(self.get_queryset().filter(pk__in=[str(i) for i in ids if _is_uuid(i)]))
        else:
            qs = self.filter_queryset(self.get_queryset())
            rows = list(qs.filter(status__in=[ExamQuestion.STATUS_DRAFT, ExamQuestion.STATUS_APPROVED]))

        res = ai_review.publish_ai_approved_questions(rows, request.user)
        if res['published_ids']:
            record_admin_action(request.user, 'EXAMBANK_AI_BULK_PUBLISH', 'exam_question',
                                res['published_ids'][0] if len(res['published_ids']) == 1 else '',
                                after={'status': ExamQuestion.STATUS_PUBLISHED},
                                extra={'count': res['published_count'], 'question_ids': res['published_ids'][:500]},
                                request=request)
        return Response(res)

    @action(detail=False, methods=['post'], url_path='assign-reviewer')
    def assign_reviewer(self, request):
        """{ids: [...], reviewer_id: '<uuid>', reason: '...'}. Assign questions to a human reviewer."""
        if not perms.can_manage(request.user):
            return _err('forbidden', status.HTTP_403_FORBIDDEN)
        ids = request.data.get('ids') or request.data.get('question_ids') or []
        reviewer_id = request.data.get('reviewer_id')
        reason = str(request.data.get('reason') or '')
        if not ids or not isinstance(ids, list) or not reviewer_id:
            return _err('invalid_assignment_request')

        from django.contrib.auth import get_user_model
        User = get_user_model()
        reviewer = User.objects.filter(pk=reviewer_id, is_active=True).first()
        if not reviewer or not (perms.can_manage(reviewer) or getattr(reviewer, 'role', '') in ('teacher', 'exam_reviewer', 'admin', 'superadmin')):
            return _err('invalid_reviewer')

        rows = list(self.get_queryset().filter(pk__in=[str(i) for i in ids if _is_uuid(i)]))
        rows = [q for q in rows if perms.can_edit_row(request.user, q)]
        if not rows:
            return _err('nothing_selected')

        res = ai_review.assign_human_reviewer(rows, reviewer, request.user, reason=reason)
        record_admin_action(request.user, 'EXAMBANK_ASSIGN_REVIEWER', 'exam_question',
                            str(rows[0].pk) if len(rows) == 1 else '',
                            extra={'reviewer_id': str(reviewer.pk), 'count': res['assigned_count']},
                            reason=reason[:500], request=request)
        return Response(res)

    @action(detail=True, methods=['post'], url_path='reopen-review')
    def reopen_review(self, request, pk=None):
        """Send a reviewed or published question back to review (reason
        required): off the student pool, key kept but no longer counted as
        checked, so a person must verify it again before it is republished."""
        q = self.get_object()
        denied = self._check_edit(q)
        if denied:
            return denied
        if not perms.can_publish(request.user):
            return _err('publish_forbidden', status.HTTP_403_FORBIDDEN)
        before = {'status': q.status, 'answer_status': q.answer_status}
        try:
            q = answers.reopen_for_review(q, request.user, str(request.data.get('reason') or ''))
        except answers.AnswerError as exc:
            return _err(exc.code)
        record_admin_action(request.user, 'EXAMBANK_REREVIEW', 'exam_question', str(q.pk), before=before,
                            after={'status': q.status, 'answer_status': q.answer_status},
                            reason=q.answer_note[:500], request=request)
        return Response(ExamQuestionSerializer(q).data)

    @action(detail=True, methods=['post'], url_path='flags')
    def flags(self, request, pk=None):
        """{add: [...], remove: [...], note}. Removing a flag needs a note;
        adding a blocking flag takes a published item off the student pool."""
        q = self.get_object()
        denied = self._check_edit(q)
        if denied:
            return denied
        add, remove = request.data.get('add') or [], request.data.get('remove') or []
        if not isinstance(add, list) or not isinstance(remove, list):
            return _err('invalid_flags')
        before = list(q.review_flags or [])
        try:
            q = answers.set_flags(q, request.user, add=add, remove=remove, note=str(request.data.get('note') or ''))
        except answers.AnswerError as exc:
            return _err(exc.code)
        if q.review_flags != before:
            record_admin_action(request.user, 'EXAMBANK_FLAGS', 'exam_question', str(q.pk),
                                before={'flags': before}, after={'flags': q.review_flags, 'status': q.status},
                                reason=str(request.data.get('note') or '')[:500], request=request)
        return Response(ExamQuestionSerializer(q).data)

    @action(detail=True, methods=['post'], url_path='accept-answer')
    def accept_answer(self, request, pk=None):
        """Make the suggestion (or the reviewer's own choice) the verified key.
        Body: {} to accept the suggestion as is, or {option_index} /
        {answer, marking_scheme}, plus optional {explanation}."""
        q = self.get_object()
        denied = self._check_edit(q)
        if denied:
            return denied
        if not perms.can_publish(request.user):
            return _err('verify_forbidden', status.HTTP_403_FORBIDDEN)
        d = request.data

        def text(key):  # absent/null = "use the suggestion's"
            return None if d.get(key) is None else str(d.get(key))

        own = d.get('option_index') not in (None, '') or d.get('answer') is not None
        if not own and q.suggested_answer and not _bool(d.get('checked')):
            # Accepting an AI suggestion as it stands needs the reviewer to say
            # they checked it (worked it, or compared it with a marking scheme).
            return _err('confirm_checked')
        before = {'answer_status': q.answer_status, 'answer_source': q.answer_source}
        try:
            q = answers.accept(q, request.user,
                               option_index=None if d.get('option_index') in (None, '') else d.get('option_index'),
                               answer=text('answer'), explanation=text('explanation'),
                               marking_scheme=text('marking_scheme'))
        except answers.AnswerError as exc:
            return _err(exc.code)
        record_admin_action(request.user, 'EXAMBANK_ANSWER_VERIFY', 'exam_question', str(q.pk), before=before,
                            after={'answer_source': q.answer_source, 'suggestion_model': (q.suggested_answer or {}).get('model', '')},
                            request=request)
        return Response(ExamQuestionSerializer(q).data)

    @action(detail=True, methods=['post'], url_path='dispute-answer')
    def dispute_answer(self, request, pk=None):
        q = self.get_object()
        denied = self._check_edit(q)
        if denied:
            return denied
        was = q.status
        try:
            q = answers.dispute(q, request.user, str(request.data.get('reason') or ''))
        except answers.AnswerError as exc:
            return _err(exc.code)
        record_admin_action(request.user, 'EXAMBANK_ANSWER_DISPUTE', 'exam_question', str(q.pk),
                            before={'status': was}, after={'status': q.status},
                            reason=q.answer_note[:500], request=request)
        return Response(ExamQuestionSerializer(q).data)

    # ── Duplicate review ───────────────────────────────────────────────

    @action(detail=True, methods=['post'], url_path='duplicate-review')
    def duplicate_review(self, request, pk=None):
        """{decision: 'not_duplicate' | 'confirmed', reason}. Nothing is deleted:
        'confirmed' rejects this copy (reversible), 'not_duplicate' clears the
        flag from the review queue while keeping which row it resembled."""
        q = self.get_object()
        denied = self._check_edit(q)
        if denied:
            return denied
        decision = request.data.get('decision')
        if decision not in (ExamQuestion.DUP_NOT_DUPLICATE, ExamQuestion.DUP_CONFIRMED) or not q.duplicate_of_id:
            return _err('invalid_duplicate_decision')
        if decision == ExamQuestion.DUP_CONFIRMED and not perms.can_publish(request.user):
            return _err('publish_forbidden', status.HTTP_403_FORBIDDEN)
        before = {'status': q.status, 'duplicate_review': q.duplicate_review}
        q.duplicate_review = decision
        q.duplicate_reviewed_by = request.user
        q.duplicate_reviewed_at = timezone.now()
        fields = ['duplicate_review', 'duplicate_reviewed_by', 'duplicate_reviewed_at', 'updated_at']
        if decision == ExamQuestion.DUP_CONFIRMED and q.status != ExamQuestion.STATUS_REJECTED:
            q.status = ExamQuestion.STATUS_REJECTED
            q.reviewed_by, q.reviewed_at = request.user, q.duplicate_reviewed_at
            fields += ['status', 'reviewed_by', 'reviewed_at']
        q.save(update_fields=fields)
        record_admin_action(request.user, 'EXAMBANK_DUPLICATE_REVIEW', 'exam_question', str(q.pk), before=before,
                            after={'status': q.status, 'duplicate_review': decision,
                                   'duplicate_of': str(q.duplicate_of_id)},
                            reason=str(request.data.get('reason') or '')[:500], request=request)
        return Response(ExamQuestionSerializer(q).data)

    # ── Diagrams ───────────────────────────────────────────────────────

    @action(detail=True, methods=['post'], url_path='diagram',
            parser_classes=[MultiPartParser, FormParser, JSONParser])
    def diagram(self, request, pk=None):
        """Give a question its own diagram: upload an image (`file`), or cut it
        out of the original page ({page, box: [x0, y0, x1, y1]} in 0–1
        fractions). {clear: true} removes the link (the asset is kept)."""
        q = self.get_object()
        denied = self._check_edit(q)
        if denied:
            return denied
        if _bool(request.data.get('clear')):
            q.diagram = None
            q.save(update_fields=['diagram', 'updated_at'])
            return Response(ExamQuestionSerializer(q).data)
        try:
            asset = diagrams.attach(q, request.FILES.get('file'), request.data)
        except diagrams.DiagramError as exc:
            return _err(exc.code, status.HTTP_503_SERVICE_UNAVAILABLE if exc.code == 'scanner_unavailable'
                        else status.HTTP_400_BAD_REQUEST)
        q.refresh_from_db()
        if ExamQuestion.FLAG_NEEDS_DIAGRAM in (q.review_flags or []):
            q = answers.set_flags(q, request.user, remove=[ExamQuestion.FLAG_NEEDS_DIAGRAM],
                                  note=_('Diagram attached.'))
        return Response(dict(ExamQuestionSerializer(q).data, asset=AssetSerializer(asset).data))

    @action(detail=False, methods=['post'])
    def bulk(self, request):
        ids = request.data.get('ids') or []
        act = request.data.get('action')
        target = {'publish': ExamQuestion.STATUS_PUBLISHED, 'approve': ExamQuestion.STATUS_APPROVED,
                  'reject': ExamQuestion.STATUS_REJECTED, 'reopen': 'reopen'}.get(act)
        if not target or not isinstance(ids, list) or not ids or len(ids) > 500:
            return _err('invalid_bulk_request')
        rows = list(self.get_queryset().filter(pk__in=[str(i) for i in ids if _is_uuid(i)]))
        reason = str(request.data.get('reason') or '')
        if target == 'reopen':
            return self._reopen_many(request, rows, reason)
        return self._set_status(request, rows, target, reason)

    def _reopen_many(self, request, rows, reason):
        if not perms.can_publish(request.user):
            return _err('publish_forbidden', status.HTTP_403_FORBIDDEN)
        if not reason.strip():
            return _err('reason_required')
        done, skipped = [], []
        for q in rows:
            if not perms.can_edit_row(request.user, q):
                skipped.append({'id': str(q.pk), 'reason': 'forbidden'})
                continue
            answers.reopen_for_review(q, request.user, reason)
            done.append(str(q.pk))
        if done:
            record_admin_action(request.user, 'EXAMBANK_REREVIEW', 'exam_question',
                                done[0] if len(done) == 1 else '', reason=reason[:500],
                                extra={'question_ids': done[:500], 'count': len(done)}, request=request)
        return Response({'updated': done, 'skipped': skipped})


def _is_uuid(v) -> bool:
    return _uuid_or_none(v) is not None


class ExamBankJobViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Progress of background work (services/jobs.py). ?active=1, ?paper=<id>,
    ?kind=. A manager sees their own jobs and their organisation's; platform
    staff see all."""
    serializer_class = ExamBankJobSerializer
    permission_classes = [IsAuthenticated, perms.CanManageExamBank]
    pagination_class = StandardPagination
    http_method_names = ['get', 'post', 'head', 'options']

    def get_queryset(self):
        user = self.request.user
        qs = ExamBankJob.objects.all()
        if not perms.is_platform_staff(user):
            q = Q(created_by=user)
            if user.organization_id:
                q |= Q(organization_id=user.organization_id)
            qs = qs.filter(q)
        jobs.expire_stale(qs)
        p = self.request.query_params
        if _bool(p.get('active')):
            qs = qs.filter(status__in=ExamBankJob.ACTIVE)
        if p.get('paper') and _is_uuid(p['paper']):
            qs = qs.filter(paper_id=p['paper'])
        if p.get('kind'):
            qs = qs.filter(kind=p['kind'])
        return qs

    def _check_control(self, job):
        user = self.request.user
        if job.created_by_id == user.pk or perms.can_edit_row(user, job):
            return None
        return _err('forbidden', status.HTTP_403_FORBIDDEN)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        job = self.get_object()
        denied = self._check_control(job)
        if denied:
            return denied
        return Response(ExamBankJobSerializer(jobs.cancel(job)).data)

    @action(detail=True, methods=['post'])
    def retry(self, request, pk=None):
        """Run a failed/cancelled job again (AI jobs: only the questions not
        finished yet). The AI off switch applies to AI jobs."""
        job = self.get_object()
        denied = self._check_control(job)
        if denied:
            return denied
        if job.kind in ExamBankJob.AI_KINDS:
            from apps.core import runtime_config
            if not runtime_config.ai_enabled():
                return _err('ai_disabled', status.HTTP_503_SERVICE_UNAVAILABLE)
        try:
            job = jobs.retry(job, request.user)
        except jobs.JobError as exc:
            return _err(exc.code, status.HTTP_409_CONFLICT)
        return Response(ExamBankJobSerializer(job).data, status=status.HTTP_202_ACCEPTED)


# ── Management: overview, metadata, AI ─────────────────────────────────

@api_view(['GET'])
@permission_classes([IsAuthenticated, perms.CanManageExamBank])
def overview(request):
    user = request.user
    qs = ExamQuestion.objects.filter(perms.visible_q(user))
    by = lambda field: {r[field]: r['n'] for r in qs.values(field).annotate(n=Count('id'))}  # noqa: E731
    papers = ExamPaper.objects.filter(perms.visible_q(user))
    subjects = list(qs.filter(status=ExamQuestion.STATUS_PUBLISHED).values('exam_type', 'subject')
                    .annotate(n=Count('id')).order_by('exam_type', '-n')[:60])
    return Response({
        'questions': {'total': qs.count(), 'by_status': by('status'), 'by_origin': by('origin'),
                      'by_exam_type': by('exam_type'),
                      'duplicates_flagged': qs.filter(duplicate_of__isnull=False, duplicate_review='',
                                                      status=ExamQuestion.STATUS_DRAFT).count(),
                      'by_answer_status': by('answer_status'),
                      'uncategorised': qs.filter(topic='').exclude(status=ExamQuestion.STATUS_REJECTED).count()},
        'papers': {'total': papers.count(),
                   'rights_unconfirmed': papers.filter(rights_confirmed=False).count(),
                   'by_status': {r['status']: r['n'] for r in papers.values('status').annotate(n=Count('id'))}},
        'published_by_subject': subjects,
        'practice': {'attempts_30d': ExamPracticeAttempt.objects.filter(
            student__in=_students_in_scope(user), submitted_at__gte=timezone.now() - timezone.timedelta(days=30)).count()},
    })


def _students_in_scope(user):
    from django.contrib.auth import get_user_model
    from apps.accounts.permissions import is_platform_staff
    User = get_user_model()
    if is_platform_staff(user):
        return User.objects.all().values('id')
    return User.objects.filter(organization_id=user.organization_id).values('id') if user.organization_id \
        else User.objects.none().values('id')


@login_required
def download_template(request):
    if not perms.can_manage(request.user):
        return HttpResponseForbidden('Forbidden')
    fmt = str(request.GET.get('format', 'csv')).lower()
    if fmt in ('xlsx', 'excel'):
        content = template_specs.generate_xlsx_template()
        resp = HttpResponse(
            content,
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        resp['Content-Disposition'] = 'attachment; filename="passmark_question_template.xlsx"'
        return resp
    elif fmt == 'json':
        content = template_specs.generate_json_template()
        resp = HttpResponse(content, content_type='application/json; charset=utf-8')
        resp['Content-Disposition'] = 'attachment; filename="passmark_question_template.json"'
        return resp
    else:
        content = template_specs.generate_csv_template()
        resp = HttpResponse(content, content_type='text/csv; charset=utf-8')
        resp['Content-Disposition'] = 'attachment; filename="passmark_question_template.csv"'
        return resp


@api_view(['GET'])
@permission_classes([IsAuthenticated, perms.CanManageExamBank])
def meta(request):
    tax = cat.taxonomy()
    return Response({
        'exam_types': [{'value': v, 'label': l} for v, l in EXAM_TYPE_CHOICES],
        'subjects': {s: sorted(spec['topics'].keys()) for s, spec in tax.items()},
        'subtopics': {s: {t: sorted((ts.get('sub') or {}).keys()) for t, ts in spec['topics'].items()}
                      for s, spec in tax.items()},
        'question_types': [{'value': v, 'label': l} for v, l in ExamQuestion.TYPE_CHOICES],
        'origins': [{'value': v, 'label': l} for v, l in ExamQuestion.ORIGIN_CHOICES],
        'statuses': [{'value': v, 'label': l} for v, l in ExamQuestion.STATUS_CHOICES],
        'paper_statuses': [{'value': v, 'label': l} for v, l in ExamPaper.STATUS_CHOICES],
        'sittings': [{'value': v, 'label': l} for v, l in ExamPaper.SITTING_CHOICES],
        'difficulties': [{'value': v, 'label': l} for v, l in DIFFICULTY_CHOICES],
        'answer_statuses': [{'value': v, 'label': l} for v, l in ExamQuestion.ANSWER_STATUS_CHOICES],
        'answer_sources': [{'value': v, 'label': l} for v, l in ExamQuestion.ANSWER_SOURCE_CHOICES],
        'capabilities': {'publish': perms.can_publish(request.user),
                         'national': perms.can_manage_national(request.user),
                         'has_organization': bool(request.user.organization_id),
                         'is_superadmin': bool(request.user.is_superuser or getattr(request.user, 'role', '') == 'superadmin')},
        'ocr_available': ocr_available(),
        'review_flags': [{'value': v, 'label': l, 'blocking': v in answers.BLOCKING_FLAGS}
                         for v, l in ExamQuestion.FLAG_CHOICES],
        # Names only: which models answer, in the order they are tried.
        'ai_providers': answers.available_providers(),
        'ai_providers_catalog': ai_review.get_available_review_providers(),
        'upload': {'extensions': ['pdf', 'docx', 'png', 'jpg', 'jpeg', 'webp'],
                   'max_mb': settings.EXAMBANK_UPLOAD_MAX_MB},
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated, perms.CanManageExamBank])
def ai_generate(request):
    """Under /api/v1/exam-bank/ai-generate/, which AITutorSwitchMiddleware's
    _AI_WORK covers, so the super admin's AI off switch applies."""
    d = request.data
    exam_type = str(d.get('exam_type') or '').upper()
    subject = cat.canonical_subject(str(d.get('subject') or ''))
    if exam_type not in EXAM_TYPES or not subject:
        return _err('exam_type_and_subject_required')
    try:
        org = perms.target_organization(request.user, _bool(d.get('national')))
    except PermissionError as exc:
        return _err(str(exc), status.HTTP_403_FORBIDDEN)
    difficulty = d.get('difficulty') if d.get('difficulty') in ('easy', 'medium', 'hard') else 'medium'
    try:
        count = int(d.get('count') or 3)
    except (TypeError, ValueError):
        count = 3
    result = ai_generation.generate(
        user=request.user, organization=org, exam_type=exam_type, subject=subject,
        topic=str(d.get('topic') or '')[:150], subtopic=str(d.get('subtopic') or '')[:150], count=count,
        difficulty=difficulty, question_type=str(d.get('question_type') or ExamQuestion.TYPE_MCQ),
        instructions=str(d.get('instructions') or '')[:500], scope_q=perms.visible_q(request.user),
    )
    if result['offline']:
        return _err('ai_unavailable', status.HTTP_503_SERVICE_UNAVAILABLE)
    return Response({'created': ExamQuestionSerializer(result['created'], many=True).data,
                     'duplicates': result['duplicates'], 'rejected': result['rejected'],
                     'model': result.get('model', '')}, status=status.HTTP_201_CREATED)


@api_view(['GET'])
@permission_classes([IsAuthenticated, perms.CanManageExamBank])
def list_reviewers(request):
    """List available human reviewers with their pending review count."""
    from django.contrib.auth import get_user_model
    User = get_user_model()
    # Users with exam_reviewer, admin, superadmin, or teacher roles
    roles = ['exam_reviewer', 'admin', 'superadmin', 'teacher']
    qs = User.objects.filter(role__in=roles, is_active=True)
    if not perms.is_platform_staff(request.user) and request.user.organization_id:
        qs = qs.filter(Q(organization=request.user.organization) | Q(role='exam_reviewer'))

    counts = dict(ExamQuestion.objects.filter(assigned_reviewer__isnull=False,
                                             status=ExamQuestion.STATUS_DRAFT)
                  .values('assigned_reviewer')
                  .annotate(c=Count('id'))
                  .values_list('assigned_reviewer', 'c'))

    reviewers = []
    for u in qs.order_by('role', 'first_name', 'last_name')[:100]:
        reviewers.append({
            'id': str(u.pk),
            'name': u.get_full_name() or u.email,
            'email': u.email,
            'role': u.role,
            'role_label': u.get_role_display() if hasattr(u, 'get_role_display') else u.role,
            'pending_count': counts.get(u.pk, 0),
        })
    return Response({'results': reviewers, 'reviewers': reviewers})


# ── Students ───────────────────────────────────────────────────────────

@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def attempts(request):
    if request.method == 'GET':
        rows = ExamPracticeAttempt.objects.filter(student=request.user)[:50]
        return Response([{
            'id': str(a.pk), 'exam_type': a.exam_type, 'subject': a.subject, 'filters': a.filters,
            'mode': a.mode, 'total': a.total, 'correct': a.correct, 'percentage': float(a.percentage),
            'grade': a.grade, 'time_used_seconds': a.time_used_seconds, 'submitted_at': a.submitted_at,
        } for a in rows])
    try:
        result = practice.record_attempt(request.user, request.data)
    except practice.AttemptRejected as exc:
        return _err(exc.code)
    a = result['attempt']
    return Response({'id': str(a.pk), 'total': a.total, 'correct': a.correct, 'answered': a.answered,
                     'percentage': float(a.percentage), 'grade': a.grade, 'replayed': not result['created']},
                    status=status.HTTP_201_CREATED if result['created'] else status.HTTP_200_OK)


# ── Exam sessions (services/sessions.py) and the catalogue ─────────────

@api_view(['GET'])
@permission_classes([AllowAny])
def catalog_api(request):
    """Exam -> subject -> year -> paper with published counts, for the viewer."""
    resp = Response({'exam_types': exam_catalog.catalog(request.user)})
    resp['Cache-Control'] = 'private, max-age=60'
    return resp


def _session_err(exc):
    return _err(exc.code, exc.http)


def _session_actor(request):
    """(user, visitor): a signed-in user, else the verified visitor of the
    `al_xv` cookie (services/visitors.py), else (None, None)."""
    from .services import visitors as exam_visitors
    user = request.user if getattr(request.user, 'is_authenticated', False) else None
    return user, (None if user is not None else exam_visitors.visitor_from_request(request))


@api_view(['GET', 'POST'])
@permission_classes([AllowAny])
def sessions_api(request):
    """GET: the caller's active sittings (to resume). POST: start one.
    Body: {mode: 'practice'|'exam', kind: 'set'|'paper'|'mock', exam_type, subject,
    count, topic, year, difficulty, source, seed, paper_label, paper_id, mock_id}.
    201 = new sitting, 200 = an already running standard exam (`resumed`).
    Signed-in users, or verified visitors (cookie al_xv; standard exams only)."""
    user, visitor = _session_actor(request)
    if user is None and visitor is None:
        if request.method == 'GET':
            # Nothing to resume yet; the exam hall lists sittings on load, so a
            # 403 here was only console noise for every new visitor (audit F-15).
            return Response({'results': []})
        return _err('visitor_not_verified', status.HTTP_403_FORBIDDEN)
    if request.method == 'GET':
        # Sittings of a full exam are reached through the attempt's own page.
        rows = exam_sessions.owned_qs(user, visitor).filter(status=ExamSession.STATUS_ACTIVE,
                                                            full_exam_attempt__isnull=True)[:20]
        out = []
        for s in rows:
            s = exam_sessions.expire_if_due(s, request=request)
            if s.status != ExamSession.STATUS_ACTIVE:
                continue
            out.append({'id': str(s.pk), 'mode': s.mode, 'kind': s.kind, 'exam_type': s.exam_type,
                        'subject': s.subject, 'title': (s.filters or {}).get('title', ''),
                        'started_at': s.started_at, 'deadline_at': s.deadline_at,
                        'total': len(s.items or []), 'answered': len(s.answers or {})})
        return Response({'now': timezone.now(), 'results': out})
    mode = str(request.data.get('mode') or '').lower()
    try:
        spec = exam_sessions.parse_spec(request.data)
        session, resumed = exam_sessions.start(user, spec, mode, visitor=visitor, request=request)
    except exam_sessions.SessionError as exc:
        if exc.code == 'guest_daily_limit' and user is not None:
            return _err(exc.code, exc.http, guest_quota=guest_quota.user_status(user))
        return _session_err(exc)
    body = exam_sessions.state(session)
    body['resumed'] = resumed
    if user is not None and guest_quota.applies_to(user):
        body['guest_quota'] = guest_quota.user_status(user)
    return Response(body, status=status.HTTP_200_OK if resumed else status.HTTP_201_CREATED)


@api_view(['GET'])
@permission_classes([AllowAny])
def session_detail(request, session_id):
    user, visitor = _session_actor(request)
    if user is None and visitor is None:
        return _err('visitor_not_verified', status.HTTP_403_FORBIDDEN)
    try:
        s = exam_sessions.get_owned(user, session_id, request=request, visitor=visitor)
    except exam_sessions.SessionError as exc:
        return _session_err(exc)
    return Response(exam_sessions.state(s))


@api_view(['PATCH'])
@permission_classes([AllowAny])
def session_answers(request, session_id):
    """Body: {answers: {question_key: option_index | null}}."""
    user, visitor = _session_actor(request)
    if user is None and visitor is None:
        return _err('visitor_not_verified', status.HTTP_403_FORBIDDEN)
    try:
        s = exam_sessions.get_owned(user, session_id, request=request, visitor=visitor)
        s = exam_sessions.save_answers(s, request.data.get('answers'), request=request)
    except exam_sessions.SessionError as exc:
        if exc.code in ('time_up', 'answer_locked'):
            s = exam_sessions.owned_qs(user, visitor).get(pk=session_id)
            return _err(exc.code, status.HTTP_409_CONFLICT, session=exam_sessions.state(s))
        return _session_err(exc)
    return Response(exam_sessions.state(s))


@api_view(['POST'])
@permission_classes([AllowAny])
def session_submit(request, session_id):
    """Idempotent: submitting a closed sitting returns its result."""
    user, visitor = _session_actor(request)
    if user is None and visitor is None:
        return _err('visitor_not_verified', status.HTTP_403_FORBIDDEN)
    try:
        s = exam_sessions.get_owned(user, session_id, request=request, visitor=visitor)
        s, _created = exam_sessions.submit(s, ExamSession.REASON_CANDIDATE, request=request)
    except exam_sessions.SessionError as exc:
        if exc.code == 'too_few_answers' and s.kind == ExamSession.KIND_WRITTEN:
            # A written paper has no 20% rule: it needs one answer.
            return Response({'detail': str(_('Write at least one answer before submitting.')),
                             'error_type': exc.code, 'status_code': exc.http, 'errors': {}}, status=exc.http)
        return _session_err(exc)
    return Response(exam_sessions.state(s))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def session_retake(request, session_id):
    """Start a fresh sitting with the same settings as the caller's failed
    timed exam (services/retake.py). Uses one attempt like any start."""
    from .services import retake
    try:
        s = exam_sessions.get_owned(request.user, session_id, request=request)
        session, resumed = retake.start(request.user, s, request=request)
    except exam_sessions.SessionError as exc:
        return _session_err(exc)
    body = exam_sessions.state(session)
    body['resumed'] = resumed
    return Response(body, status=status.HTTP_200_OK if resumed else status.HTTP_201_CREATED)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def progress_api(request):
    data = practice.progress(request.user)
    for r in data['recent']:
        r['percentage'] = float(r['percentage'])
    return Response(data)


@login_required
def progress_page(request):
    from apps.accounts import guardians

    # A parent/guardian reads a linked child's report (read-only); the child
    # picker lists only APPROVED links. Anyone else only ever sees their own.
    children = guardians.children_of(request.user) if guardians.is_guardian_role(request.user) else []
    target = request.user
    wanted = request.GET.get('student', '')
    if wanted:
        child_id = _uuid_or_none(wanted)
        target = next((c for c in children if str(c.pk) == child_id), None)
        if target is None:
            raise Http404
    elif children:
        target = children[0]
    viewing_child = target.pk != request.user.pk

    data = practice.progress(target)
    for s in data['subjects']:
        trend = s['trend']
        s['spark'] = ' '.join(f'{round(i * 100 / max(len(trend) - 1, 1), 1)},{round(40 - p * 0.36, 1)}'
                              for i, p in enumerate(trend))
    summary = reports.student_summary(target)
    return render(request, 'exams/progress.html', {
        'children': children,
        'target': target,
        'viewing_child': viewing_child,
        'target_name': reports.student_name(target),
        'p': data,
        'quiz_attempts': summary.get('quiz_attempts', []),
        'quiz_count': summary.get('quiz_count', 0),
        'quiz_average': summary.get('quiz_average'),
        'quiz_best': summary.get('quiz_best'),
        'full_attempts': reports.full_rows(reports.student_full_attempts(target)),
        'can_view_class_reports': reports.can_view_class_reports(request.user),
    })


# ── Reports (who may see what: services/reports.py) ───────────────────

def _pdf(content: bytes, filename: str, inline: bool) -> HttpResponse:
    resp = HttpResponse(content, content_type='application/pdf')
    resp['Content-Disposition'] = f'{"inline" if inline else "attachment"}; filename="{filename}"'
    resp['X-Frame-Options'] = 'SAMEORIGIN'
    resp['Cache-Control'] = 'private, no-store'
    return resp


def _slug(s):
    return ''.join(c if c.isalnum() else '-' for c in str(s)).strip('-')[:40] or 'report'


def _uuid_or_none(v):
    import uuid
    try:
        return str(uuid.UUID(str(v)))
    except (TypeError, ValueError):
        return None


@login_required
def attempt_page(request, attempt_id):
    from .services.recommendations import analyze_exam_attempt

    a = get_object_or_404(reports.attempts_in_scope(request.user), pk=attempt_id)
    rec_data = analyze_exam_attempt(a)
    return render(request, 'exams/attempt_report.html', {
        'a': a, 'items': reports.attempt_items(a, viewer=request.user), 'topics': reports.attempt_topics(a),
        'recommendations': rec_data.get('recommendations', []),
        'improvement_summary': rec_data.get('summary_line', ''),
        'needs_improvement': rec_data.get('needs_improvement', False),
        'student_name': reports.student_name(a.student), 'own': a.student_id == request.user.pk,
        'identity': reports.identity_text(reports.student_identity(a.student)),
        'wrong': a.answered - a.correct, 'skipped': a.total - a.answered,
        'can_delete': reports.staff_attempts(request.user).filter(pk=a.pk).exists(),
        'is_superadmin': reports.is_superadmin(request.user),
        'done': request.GET.get('done', '') if request.GET.get('done', '') in DELETE_RESULTS else '',
    })


@login_required
def attempt_pdf(request, attempt_id, fmt='pdf'):
    from utils.xlsx_export import xlsx_response
    a = get_object_or_404(reports.attempts_in_scope(request.user), pk=attempt_id)
    if a.student_id != request.user.pk:
        record_admin_action(request.user, 'EXAM_REPORT_EXPORT', 'exam_attempt', str(a.pk),
                            extra={'student_id': str(a.student_id), 'file': fmt}, request=request)
    stem = f'exam-{a.exam_type}-{_slug(a.subject)}-{timezone.localtime(a.submitted_at):%Y%m%d-%H%M}'
    if fmt == 'xlsx':
        return _no_store(xlsx_response(f'{stem}.xlsx', reports.attempt_sheets(a)))
    return _pdf(reports.attempt_pdf(a, request.user), f'{stem}.pdf', request.GET.get('inline') == '1')


def _no_store(resp):
    resp['Cache-Control'] = 'private, no-store'
    return resp


@login_required
def student_report_pdf(request, student_id=None, fmt='pdf'):
    from django.contrib.auth import get_user_model

    from utils.xlsx_export import xlsx_response
    student = request.user
    if student_id is not None:
        student = get_object_or_404(get_user_model(), pk=student_id)
        if not reports.can_view_student(request.user, student):
            raise Http404
    if student.pk != request.user.pk:
        record_admin_action(request.user, 'EXAM_REPORT_EXPORT', 'user', str(student.pk),
                            extra={'file': fmt, 'kind': 'student'}, request=request)
    stem = f'exam-report-{_slug(reports.student_name(student))}-{timezone.localtime():%Y%m%d}'
    if fmt == 'xlsx':
        return _no_store(xlsx_response(f'{stem}.xlsx', reports.student_sheets(student)))
    return _pdf(reports.student_pdf(student, request.user), f'{stem}.pdf', request.GET.get('inline') == '1')


# ── Deleting results (rules in services/reports.py) ───────────────────

DELETE_RESULTS = ('deleted', 'requested', 'approved', 'rejected', 'not_found', 'already_requested',
                  'reason_required', 'not_pending', 'forbidden')


def _back(request, fallback='/exams/reports/'):
    from django.utils.http import url_has_allowed_host_and_scheme
    nxt = request.POST.get('next') or ''
    if not (nxt.startswith('/exams/') and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()})):
        nxt = fallback
    return nxt


def _with_done(url, code):
    return f"{url}{'&' if '?' in url else '?'}done={code}"


@login_required
def attempt_delete(request, attempt_id):
    from django.core.exceptions import PermissionDenied
    from django.shortcuts import redirect
    if request.method != 'POST':
        return HttpResponse(status=405)
    if not reports.can_view_class_reports(request.user):
        raise PermissionDenied
    try:
        code = reports.request_or_delete(request.user, attempt_id, request.POST.get('reason', ''), request=request)
    except reports.DeleteRejected as exc:
        code = exc.code
    nxt = _back(request)
    if code == 'deleted' and f'/attempts/{attempt_id}/' in nxt:
        nxt = '/exams/reports/'          # the detail page is gone
    return redirect(_with_done(nxt, code))


@login_required
def attempt_delete_decide(request, attempt_id):
    from django.core.exceptions import PermissionDenied
    from django.shortcuts import redirect
    if request.method != 'POST':
        return HttpResponse(status=405)
    if not reports.is_superadmin(request.user):
        raise PermissionDenied
    approve = request.POST.get('decision') == 'approve'
    try:
        code = reports.decide_delete(request.user, attempt_id, approve, request=request)
    except reports.DeleteRejected as exc:
        code = exc.code
    nxt = _back(request)
    if code == 'approved' and f'/attempts/{attempt_id}/' in nxt:
        nxt = '/exams/reports/'
    return redirect(_with_done(nxt, code))


def _class_filters(request):
    exam_type = request.GET.get('exam_type', '').strip().upper()
    return {
        'q': request.GET.get('q', '').strip()[:100],
        'exam_type': exam_type if exam_type in EXAM_TYPES else '',
        'subject': request.GET.get('subject', '').strip()[:100],
        'student_id': _uuid_or_none(request.GET.get('student', '')),
    }


@login_required
def class_reports_page(request):
    from urllib.parse import urlencode

    from django.contrib.auth import get_user_model
    from django.core.exceptions import PermissionDenied
    from django.core.paginator import Paginator
    if not reports.can_view_class_reports(request.user):
        raise PermissionDenied
    f = _class_filters(request)
    student = None
    if f['student_id']:
        student = get_user_model().objects.filter(pk=f['student_id']).first()
        if student is None or not reports.can_view_student(request.user, student):
            raise Http404
    qs = reports.class_rows(request.user, **f)
    quiz_qs = reports.class_quiz_rows(request.user, **f)
    page = Paginator(qs, 25).get_page(request.GET.get('page'))
    query = urlencode({k: v for k, v in (('q', f['q']), ('exam_type', f['exam_type']), ('subject', f['subject']),
                                          ('student', f['student_id'] or '')) if v})
    # order_by() first: with class_rows' -submitted_at ordering, DISTINCT would apply to
    # (subject, submitted_at) pairs and the slice would drop subjects of older attempts.
    subjects = sorted(reports.class_rows(request.user).order_by().values_list('subject', flat=True).distinct()[:200])
    return render(request, 'exams/class_reports.html', {
        'f': f, 'page': page, 'students': reports.per_student(qs)[:200], 'student': student,
        'summary': reports.student_summary(student) if student else None,
        'quiz_attempts': list(quiz_qs[:50]),
        'quiz_total': quiz_qs.count(),
        'full_attempts': reports.full_rows(reports.class_full_rows(request.user, **f), limit=50),
        'query': query, 'exam_types': EXAM_TYPES, 'subjects': subjects, 'total': page.paginator.count,
        'is_superadmin': reports.is_superadmin(request.user),
        'pending': list(reports.pending_deletions(request.user)[:100]),
        'done': request.GET.get('done', '') if request.GET.get('done', '') in DELETE_RESULTS else '',
        'here': request.get_full_path(),
    })


@login_required
def class_reports_export(request):
    from django.core.exceptions import PermissionDenied
    if not reports.can_view_class_reports(request.user):
        raise PermissionDenied
    kind = request.GET.get('file', 'csv')
    if kind not in ('csv', 'pdf', 'xlsx'):
        kind = 'csv'
    f = _class_filters(request)
    qs = reports.class_rows(request.user, **f)
    quiz_qs = reports.class_quiz_rows(request.user, **f)
    full_qs = reports.class_full_rows(request.user, **f)
    record_admin_action(request.user, 'EXAM_REPORT_EXPORT', 'exam_attempt', '',
                        extra={'file': kind, 'kind': 'class', 'rows': qs.count(),
                               'filters': {k: v for k, v in f.items() if v}}, request=request)
    stamp = f'{timezone.localtime():%Y%m%d-%H%M}'
    if kind == 'pdf':
        return _pdf(reports.class_pdf(qs, request.user, quiz_qs=quiz_qs, full_qs=full_qs), f'exam-class-report-{stamp}.pdf', request.GET.get('inline') == '1')
    if kind == 'xlsx':
        from utils.xlsx_export import xlsx_response
        return _no_store(xlsx_response(f'exam-class-report-{stamp}.xlsx', reports.class_sheets(qs, quiz_qs=quiz_qs, full_qs=full_qs)))
    resp = HttpResponse('﻿' + reports.class_csv(qs, full_qs=full_qs), content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="exam-class-report-{stamp}.csv"'
    resp['Cache-Control'] = 'private, no-store'
    return resp


@login_required
def manage_page(request):
    from django.core.exceptions import PermissionDenied
    if not perms.can_manage(request.user):
        raise PermissionDenied
    return render(request, 'admin_tools/exam_bank.html',
                  {'exambank_upload_max_mb': settings.EXAMBANK_UPLOAD_MAX_MB})


def free_exam_page(request):
    """/exams/free/: the free standard exam for people without an account
    (verified phone or email, services/visitors.py). Signed-in users have the
    exam hall instead."""
    from django.shortcuts import redirect
    if request.user.is_authenticated:
        return redirect('/exams/practice/')
    from .services.simulator import COUNT_CHOICES
    return render(request, 'exams/free.html', {'hall_config': {
        'tier': 'WASSCE', 'subject': '', 'count': 20, 'mode': 'exam', 'topic': '', 'year': '',
        'difficulty': '', 'source': 'all', 'topics': [], 'allowed': list(EXAM_TYPES),
        'counts': list(COUNT_CHOICES), 'visitor': True}})


def _simulator_params(request, data):
    """Paper settings for /exams/practice/ from `data` (GET or POST)."""
    import secrets
    from urllib.parse import urlencode
    from apps.accounts.levels import allowed_exam_types, default_exam_type, effective_level
    from .services.practice import SOURCES, filter_choices
    from .services.simulator import BUILTIN_NATIONAL_QUESTIONS, COUNT_CHOICES, available_subjects

    level = effective_level(request.user) if request.user.is_authenticated else {
        'code': '', 'label': '', 'source': '', 'age': None, 'restricted': False}
    allowed_tiers = allowed_exam_types(request.user, level)
    tier = str(data.get('tier', '')).strip().upper() or default_exam_type(request.user, level)
    if tier not in allowed_tiers:
        tier = allowed_tiers[0]

    country = str(data.get('country', '')).strip().upper()
    if country not in ('WA', 'SL', 'NG', 'GH', 'INTL'):
        country = ''

    subject = str(data.get('subject', '')).strip()
    mode = str(data.get('mode', 'exam')).strip().lower()
    if mode not in ('exam', 'practice'):
        mode = 'exam'

    tier_subjects = available_subjects(tier, request.user, country=country)
    if subject not in tier_subjects and tier_subjects:
        subject = tier_subjects[0]

    try:
        count = int(data.get('count', 20))
    except (TypeError, ValueError):
        count = 20
    if count not in COUNT_CHOICES:
        count = min(COUNT_CHOICES, key=lambda c: abs(c - count))

    try:
        seed = int(str(data.get('paper', '')), 16) & 0xFFFFFFFF
    except (TypeError, ValueError):
        seed = secrets.randbelow(1 << 32)

    strands = {it['strand'] for it in BUILTIN_NATIONAL_QUESTIONS.get(tier, {}).get(subject, [])}
    choices = filter_choices(request.user, tier, subject, strands)
    topic = str(data.get('topic', '')).strip()
    topic = next((t for t in choices['topics'] if t.lower() == topic.lower()), '')
    try:
        year = int(data.get('year', ''))
    except (TypeError, ValueError):
        year = None
    if year not in choices['years']:
        year = None
    difficulty = str(data.get('difficulty', '')).strip().lower()
    if difficulty not in ('easy', 'medium', 'hard'):
        difficulty = ''
    source = str(data.get('source', 'all')).strip().lower()
    if source not in SOURCES:
        source = 'all'
    if not request.user.is_authenticated:
        if source == 'past':
            source = 'all'
        year = None
        choices['years'] = []
    filters = {k: v for k, v in (('topic', topic), ('year', year or ''), ('difficulty', difficulty),
                                 ('country', country),
                                 ('source', '' if source == 'all' else source)) if v}
    base_query = urlencode(dict({'tier': tier, 'subject': subject, 'count': count, 'mode': mode}, **filters))
    return {
        'level': level, 'allowed_tiers': allowed_tiers, 'tier': tier, 'country': country,
        'subject': subject, 'mode': mode, 'count': count, 'seed': seed, 'topic': topic,
        'year': year, 'difficulty': difficulty, 'source': source, 'choices': choices,
        'filters': filters, 'base_query': base_query, 'tier_subjects': tier_subjects,
        'count_choices': COUNT_CHOICES,
    }


def national_exam_simulator_view(request):
    """Server-rendered PassMark Online CBT Exam Practice & Timed Mock Hall."""
    from . import full_exam_views
    from .services import guest_quota
    from .services.simulator import SECONDS_PER_QUESTION, question_pool_size

    p = _simulator_params(request, request.GET)
    tier = p['tier']
    signed_in = request.user.is_authenticated
    new_cookie = ''
    if signed_in:
        pool = {}
        quota = guest_quota.user_status(request.user)
    else:
        pool = question_pool_size(tier, p['subject'], request.user, country=p['country'])
        cookie = guest_quota.visitor_cookie(request)
        if not cookie:
            new_cookie = cookie = guest_quota.new_cookie_value()
        quota = guest_quota.visitor_status(request, cookie)

    response = render(request, 'exams/simulator.html', {
        'current_tier': tier,
        'current_country': p['country'],
        'allowed_tiers': p['allowed_tiers'],
        'level': p['level'],
        'current_subject': p['subject'],
        'current_mode': p['mode'],
        'current_count': p['count'],
        'current_topic': p['topic'],
        'current_year': p['year'],
        'current_difficulty': p['difficulty'],
        'current_source': p['source'],
        'topic_choices': p['choices']['topics'],
        'year_choices': p['choices']['years'],
        'filters_active': bool(p['filters']),
        'base_query': p['base_query'],
        'count_choices': p['count_choices'],
        'paper_id': f"{p['seed']:08x}",
        'tier_subjects': p['tier_subjects'],
        'time_limit_seconds': SECONDS_PER_QUESTION.get(tier, 60) * max(p['count'], 1),
        'pool': pool,
        'signed_in': signed_in,
        'guest_quota': quota,
        'full_exam_cards': full_exam_views.hall_cards(request.user) if signed_in else [],
        'hall_config': {
            'tier': tier, 'country': p['country'], 'subject': p['subject'], 'count': p['count'],
            'mode': p['mode'], 'topic': p['topic'], 'year': p['year'] or '',
            'difficulty': p['difficulty'], 'source': p['source'], 'topics': p['choices']['topics'],
            'allowed': list(p['allowed_tiers']), 'counts': list(p['count_choices']), 'guestQuota': quota,
        },
    })
    if new_cookie:
        guest_quota.set_cookie(response, new_cookie)
    return response


def visitor_practice_paper(request):
    """POST /exams/practice/paper/ — signed-out guest study paper."""
    from django.http import HttpResponseNotAllowed, JsonResponse
    from django.utils.translation import gettext
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    from .services import guest_quota
    from .services.simulator import SECONDS_PER_QUESTION, get_simulator_questions
    if request.user.is_authenticated:
        return JsonResponse({'detail': gettext('Signed-in users practise in the exam hall.'),
                             'error_type': 'signed_in'}, status=400)
    p = _simulator_params(request, request.POST)
    cookie = guest_quota.visitor_cookie(request)
    new_cookie = '' if cookie else guest_quota.new_cookie_value()
    cookie = cookie or new_cookie
    paper = f"{p['seed']:08x}"
    quota = guest_quota.claim_visitor_paper(request, cookie, paper)
    if not quota.pop('allowed'):
        resp = JsonResponse({'detail': gettext("You have used all of today's guest practice papers. "
                                         "Practice opens again tomorrow, or sign in to keep going."),
                             'error_type': 'guest_daily_limit', 'quota': quota}, status=429)
    else:
        questions = get_simulator_questions(
            exam_tier=p['tier'], subject=p['subject'], count=p['count'], seed=p['seed'],
            user=request.user, topic=p['topic'], year=None, difficulty=p['difficulty'],
            source=p['source'], include_past=False, country=p['country'])
        resp = JsonResponse({'paper': paper, 'questions': questions, 'quota': quota,
                             'time_limit_seconds': SECONDS_PER_QUESTION.get(p['tier'], 60) * max(len(questions), 1)})
    resp['Cache-Control'] = 'no-store'
    if new_cookie:
        guest_quota.set_cookie(resp, new_cookie)
    return resp


@login_required
def access_codes_admin_page(request):
    """/admin-tools/exam-access-codes/: PassMark Online Voucher Generator, QR Print & Sales Console."""
    import json
    from django.core.exceptions import PermissionDenied
    from apps.billing import services as billing_services
    from apps.billing.models import ExamPlan
    from .services import exam_admin

    if not exam_admin.can_manage_access_codes(request.user):
        raise PermissionDenied
    if not ExamPlan.objects.exists():
        billing_services.seed_default_plans()
    plans_qs = ExamPlan.objects.filter(is_active=True).order_by('sort_order', 'price')
    plans = [
        {
            'id': str(p.id),
            'name': p.name,
            'code': p.code,
            'plan_kind': p.plan_kind,
            'currency': p.currency,
            'price': f'{p.price:.2f}',
            'valid_days': p.valid_days,
            'attempts_count': p.attempts_count,
            'exam_types': list(p.exam_types or []),
        }
        for p in plans_qs
    ]
    return render(request, 'admin_tools/exam_access_codes.html', {
        'exam_types': list(EXAM_TYPES),
        'plans': plans,
        'is_sales_only': exam_admin.is_sales(request.user),
        'user_role': getattr(request.user, 'role', ''),
        'min_sle_price': '2.00',
    })


def redeem_code_redirect_view(request):
    """/redeem/?code=...: Clean QR redemption shortlink redirecting to /pricing/?code=XXXXX-XXXXX."""
    from urllib.parse import quote
    from django.shortcuts import redirect
    from .services import access_codes
    from .services.code_alphabet import JOIN_ALPHABET

    raw = str(request.GET.get('code') or '').strip()
    if not raw:
        return redirect('/pricing/')
    norm = access_codes.normalise(raw)
    if len(norm) == access_codes.CODE_LENGTH and all(ch in JOIN_ALPHABET for ch in norm):
        formatted = access_codes.display(norm)
    else:
        formatted = raw.upper()
    return redirect(f'/pricing/?code={quote(formatted)}')


@login_required
def exam_settings_page(request):
    """/admin-tools/exam-settings/: durations, institution policies, access codes,
    mock exams and exam reports. The API scopes every list to the viewer's own
    institution unless they are platform staff."""
    from django.core.exceptions import PermissionDenied
    from apps.accounts.permissions import can_manage_platform_config
    if not request.user.has_role_or_above('admin'):
        raise PermissionDenied
    from apps.exambank.services import exam_admin
    return render(request, 'admin_tools/exam_settings.html', {
        'is_platform': exam_admin.is_platform(request.user),
        'can_system_config': can_manage_platform_config(request.user),
    })


def _admin_results_scope(user):
    """ExamSession rows an admin may inspect on the exam-results console.

    Platform staff (superadmins / admins with no organisation) see every
    sitting. Institution admins see only their own organisation's candidates —
    never other tenants' sittings and never guest visitors (whose PII belongs
    to the platform, not to any one school). Anyone else gets PermissionDenied.

    Written full-exam sittings are left out (spec §9): they carry no
    percentage of their own (saved as 0) and are scored on the full exam's
    result instead.
    """
    from django.core.exceptions import PermissionDenied

    sittings = ExamSession.objects.exclude(kind=ExamSession.KIND_WRITTEN)
    if user.is_superuser or perms.is_platform_staff(user) or (
        user.is_staff and not getattr(user, 'organization_id', None)
    ):
        return sittings
    if user.has_role_or_above('admin') and getattr(user, 'organization_id', None):
        return sittings.filter(
            organization_id=user.organization_id, visitor__isnull=True,
        )
    raise PermissionDenied


@login_required
def admin_exam_results_page(request):
    """Admin & superadmin list of all practice exam results, with filtering for
    Free practice vs Paid/Enrolled practice, tier, status, mode, and candidate search."""
    from django.core.exceptions import PermissionDenied
    from django.core.paginator import Paginator
    from django.db.models import Avg, Count, Q
    from urllib.parse import urlencode

    scope = _admin_results_scope(request.user)
    qs = scope.select_related('user', 'visitor', 'organization', 'attempt')

    # Filters
    practice_type = request.GET.get('practice_type', '').strip().lower()
    exam_type = request.GET.get('exam_type', '').strip().upper()
    status_filter = request.GET.get('status', '').strip().lower()
    mode = request.GET.get('mode', '').strip().lower()
    q = request.GET.get('q', '').strip()
    date_from = request.GET.get('from', '').strip()
    date_to = request.GET.get('to', '').strip()

    # Practice type filter: free vs paid
    if practice_type == 'free':
        qs = qs.filter(Q(visitor__isnull=False) | Q(entitlement_source='free'))
    elif practice_type == 'paid':
        qs = qs.filter(user__isnull=False, visitor__isnull=True).exclude(entitlement_source='free')

    if exam_type in EXAM_TYPES:
        qs = qs.filter(exam_type=exam_type)

    if status_filter and status_filter != 'all':
        qs = qs.filter(status=status_filter)

    if mode in ('exam', 'practice'):
        qs = qs.filter(mode=mode)

    if q:
        qs = qs.filter(
            Q(subject__icontains=q) |
            Q(user__first_name__icontains=q) |
            Q(user__last_name__icontains=q) |
            Q(user__email__icontains=q) |
            Q(user__phone__icontains=q) |
            Q(user__username__icontains=q) |
            Q(visitor__full_name__icontains=q) |
            Q(visitor__contact_masked__icontains=q)
        )

    if date_from:
        qs = qs.filter(started_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(started_at__date__lte=date_to)

    # Base KPIs
    base_qs = scope
    total_count = base_qs.count()
    free_count = base_qs.filter(Q(visitor__isnull=False) | Q(entitlement_source='free')).count()
    paid_count = base_qs.filter(user__isnull=False, visitor__isnull=True).exclude(entitlement_source='free').count()

    filtered_stats = qs.aggregate(
        avg_score=Avg('percentage'),
        submitted_count=Count('id', filter=Q(status='submitted')),
        passed_count=Count('id', filter=Q(percentage__gte=50, status='submitted'))
    )
    avg_score = round(float(filtered_stats['avg_score'] or 0), 1) if filtered_stats['avg_score'] is not None else 0.0
    submitted_n = filtered_stats['submitted_count'] or 0
    passed_n = filtered_stats['passed_count'] or 0
    pass_rate = round(float(passed_n * 100.0 / max(submitted_n, 1)), 1) if submitted_n else 0.0

    qs = qs.order_by('-started_at')
    paginator = Paginator(qs, 25)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    query_params = {
        'practice_type': practice_type,
        'exam_type': exam_type,
        'status': status_filter,
        'mode': mode,
        'q': q,
        'from': date_from,
        'to': date_to,
    }
    query_string = urlencode({k: v for k, v in query_params.items() if v and v != 'all'})

    for s in page_obj:
        if s.visitor:
            s.display_name = s.visitor.full_name
            s.display_contact = s.visitor.contact_masked
            s.is_free_practice = True
            s.display_user_type = 'Visitor'
        elif s.user:
            s.display_name = s.user.get_full_name() or s.user.username
            s.display_contact = s.user.phone or s.user.email or ''
            s.is_free_practice = (s.entitlement_source == 'free')
            s.display_user_type = s.user.role.title() if getattr(s.user, 'role', '') else 'Student'
        else:
            s.display_name = 'Anonymous'
            s.display_contact = '—'
            s.is_free_practice = True
            s.display_user_type = 'Guest'

    return render(request, 'admin_tools/exam_results.html', {
        'page': page_obj,
        'f': query_params,
        'query': query_string,
        'exam_types': EXAM_TYPES,
        'total_count': total_count,
        'free_count': free_count,
        'paid_count': paid_count,
        'avg_score': avg_score,
        'pass_rate': pass_rate,
        'filtered_total': paginator.count,
    })


@login_required
def admin_exam_results_export(request):
    """Export practice exam results to CSV or XLSX for administrators."""
    import csv
    from django.core.exceptions import PermissionDenied
    from django.db.models import Q

    qs = _admin_results_scope(request.user).select_related('user', 'visitor')

    practice_type = request.GET.get('practice_type', '').strip().lower()
    exam_type = request.GET.get('exam_type', '').strip().upper()
    status_filter = request.GET.get('status', '').strip().lower()
    mode = request.GET.get('mode', '').strip().lower()
    q = request.GET.get('q', '').strip()

    if practice_type == 'free':
        qs = qs.filter(Q(visitor__isnull=False) | Q(entitlement_source='free'))
    elif practice_type == 'paid':
        qs = qs.filter(user__isnull=False, visitor__isnull=True).exclude(entitlement_source='free')

    if exam_type in EXAM_TYPES:
        qs = qs.filter(exam_type=exam_type)
    if status_filter and status_filter != 'all':
        qs = qs.filter(status=status_filter)
    if mode in ('exam', 'practice'):
        qs = qs.filter(mode=mode)
    if q:
        qs = qs.filter(
            Q(subject__icontains=q) |
            Q(user__first_name__icontains=q) |
            Q(user__last_name__icontains=q) |
            Q(user__email__icontains=q) |
            Q(visitor__full_name__icontains=q) |
            Q(visitor__contact_masked__icontains=q)
        )

    qs = qs.order_by('-started_at')[:2500]
    fmt = request.GET.get('file', 'csv').lower()
    stamp = timezone.localtime().strftime('%Y%m%d-%H%M')

    if fmt == 'xlsx':
        from utils.xlsx_export import xlsx_response
        rows = [
            ['Candidate Name', 'Contact', 'User Type', 'Practice Type', 'Tier', 'Subject', 'Paper', 'Score (%)', 'Grade', 'Correct', 'Total', 'Status', 'Date']
        ]
        for s in qs:
            name = s.visitor.full_name if s.visitor else (s.user.get_full_name() or s.user.username if s.user else '')
            contact = s.visitor.contact_masked if s.visitor else (s.user.phone or s.user.email if s.user else '')
            ptype = 'Free Practice' if (s.visitor or s.entitlement_source == 'free') else 'Paid / Enrolled'
            rows.append([
                name, contact, 'Visitor' if s.visitor else ('Student' if s.user else 'Guest'),
                ptype, s.exam_type, s.subject, s.paper_label or (str(s.year) if s.year else '—'),
                float(s.percentage), s.grade, s.correct, s.total, s.status,
                timezone.localtime(s.started_at).strftime('%Y-%m-%d %H:%M') if s.started_at else ''
            ])
        # build_xlsx takes (title, header, rows) triples.
        return xlsx_response(f'practice-exam-results-{stamp}.xlsx', [('Results', rows[0], rows[1:])])

    from .services.reports import _cell as csv_safe  # neutralise =,+,-,@ formula cells

    resp = HttpResponse(content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="practice-exam-results-{stamp}.csv"'
    resp['Cache-Control'] = 'private, no-store'
    writer = csv.writer(resp)
    writer.writerow(['Candidate Name', 'Contact', 'User Type', 'Practice Type', 'Tier', 'Subject', 'Paper', 'Score (%)', 'Grade', 'Correct', 'Total', 'Status', 'Date'])
    for s in qs:
        name = s.visitor.full_name if s.visitor else (s.user.get_full_name() or s.user.username if s.user else '')
        contact = s.visitor.contact_masked if s.visitor else (s.user.phone or s.user.email if s.user else '')
        ptype = 'Free Practice' if (s.visitor or s.entitlement_source == 'free') else 'Paid / Enrolled'
        writer.writerow([
            csv_safe(name), csv_safe(contact), 'Visitor' if s.visitor else ('Student' if s.user else 'Guest'),
            ptype, s.exam_type, csv_safe(s.subject), csv_safe(s.paper_label or (str(s.year) if s.year else '—')),
            float(s.percentage), csv_safe(s.grade), s.correct, s.total, s.status,
            timezone.localtime(s.started_at).strftime('%Y-%m-%d %H:%M') if s.started_at else ''
        ])
    return resp


@login_required
def admin_exam_session_detail(request, session_id):
    """JSON API returning full sitting answers and questions for admin inspection."""
    from django.core.exceptions import PermissionDenied
    from django.http import JsonResponse
    s = get_object_or_404(
        _admin_results_scope(request.user).select_related('user', 'visitor', 'attempt'),
        pk=session_id,
    )
    return JsonResponse(exam_sessions.state(s))


def voucher_stock_page(request):
    """/admin-tools/exam-access-codes/stock/: generated voucher stock, printed or not."""
    from django.core.exceptions import PermissionDenied
    from .services import exam_admin

    if not exam_admin.can_manage_access_codes(request.user):
        raise PermissionDenied
    return render(request, 'admin_tools/voucher_stock.html', {
        'can_print': not exam_admin.is_sales(request.user),
    })


# ── View-only original papers for candidates (services/paper_viewer.py) ──

@api_view(['GET'])
@permission_classes([IsAuthenticated])
@throttle_classes([PaperViewThrottle])
def paper_view_meta(request, paper_id):
    """What the viewer needs to page through a paper. Never the file itself."""
    from .services import paper_viewer
    paper = paper_viewer.get_viewable(request.user, paper_id)
    if paper is None:
        return _err('not_found', status.HTTP_404_NOT_FOUND)
    return Response(paper_viewer.meta(request.user, paper))


@api_view(['GET'])
@permission_classes([IsAuthenticated])
@throttle_classes([PaperViewPageThrottle])
def paper_view_page(request, paper_id, number):
    """One watermarked page image; not cached, shown inline only."""
    from .services import paper_viewer
    paper = paper_viewer.get_viewable(request.user, paper_id)
    png = paper_viewer.watermarked_page(request.user, paper, number) if paper is not None else None
    if png is None:
        return _err('not_found', status.HTTP_404_NOT_FOUND)
    resp = HttpResponse(png, content_type='image/png')
    resp['Cache-Control'] = 'private, no-store'
    resp['X-Content-Type-Options'] = 'nosniff'
    resp['Content-Disposition'] = f'inline; filename="page-{int(number)}.png"'
    return resp
