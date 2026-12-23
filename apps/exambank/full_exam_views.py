"""Full exam admin API (/api/v1/exam-bank/full-exams/) and page
(/admin-tools/full-exams/). Tenant rules come from services/exam_admin.py and
assembly rules from services/full_exams.py."""
from decimal import Decimal, InvalidOperation

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Exists, OuterRef, ProtectedError
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.translation import gettext as _
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from apps.accounts.audit_chain import record_admin_action
from apps.accounts.models import Organization
from utils.ids import parse_uuid
from utils.pagination import StandardPagination
from utils.throttling import FullExamStartThrottle, MarkingThrottle, WrittenPhotoThrottle

from .access_views import ADMIN_PERMS
from .models import ExamPaper, ExamSession, FullExam, FullExamAttempt, FullExamPaper, WrittenAnswer
from .services import exam_admin, full_exams, written, written_marking
from .services import sessions as exam_sessions

def _error(exc: full_exams.FullExamError):
    texts = {'not_ready': _('This exam is not ready to publish.'),
             'published_locked': _('Unpublish this exam before changing its papers.'),
             'has_attempts': _('Candidates have already sat this exam, so it cannot be deleted. '
                               'Unpublish it instead.'),
             'has_attempts_update': _('Candidates have already sat this exam, so its papers, weights, exam '
                                      'type, subject and year cannot change. Create a new full exam instead.')}
    key = getattr(exc, 'text_key', exc.code)
    return Response({'detail': str(texts.get(key, exc.code)), 'status_code': exc.status,
                     'error_type': exc.code, 'errors': dict(exc.extra)}, status=exc.status)


class PaperLinksField(serializers.Field):
    """Read: rich rows. Write: ``[{paper_id, position, weight}]``."""

    def to_representation(self, instance):
        rows = []
        for fp in full_exams.exam_paper_rows(instance):
            rows.append({
                'id': str(fp.pk), 'paper_id': str(fp.paper_id), 'paper_label': fp.paper.paper_label,
                'title': fp.paper.title, 'position': fp.position, 'role': fp.role,
                'weight': None if fp.weight is None else f'{fp.weight:.2f}',
                'max_marks': f'{full_exams.paper_max_marks(fp):.2f}',
                'effective_weight': f'{full_exams.effective_weight(fp):.2f}',
                'rights_confirmed': fp.paper.rights_confirmed,
            })
        return rows

    def get_attribute(self, instance):
        return instance

    def to_internal_value(self, data):
        if not isinstance(data, list):
            raise ValidationError(_('Send a list of papers.'))
        if len(data) > 6:
            raise ValidationError(_('A full exam has at most 6 papers.'))
        out, positions, ids = [], set(), set()
        for item in data:
            if not isinstance(item, dict):
                raise ValidationError(_('Each paper needs a paper_id and a position.'))
            pid = parse_uuid(item.get('paper_id'))
            if pid is None:
                raise ValidationError(_('Choose a valid paper.'))
            try:
                pos = int(item.get('position'))
            except (TypeError, ValueError):
                raise ValidationError(_('Each paper needs a position.'))
            if pos < 1:
                raise ValidationError(_('Positions start at 1.'))
            if pos in positions:
                raise ValidationError(_('Two papers have the same position.'))
            if pid in ids:
                raise ValidationError(_('A paper can be used only once in an exam.'))
            positions.add(pos)
            ids.add(pid)
            weight = item.get('weight')
            if weight in (None, ''):
                weight = None
            else:
                try:
                    weight = Decimal(str(weight))
                except InvalidOperation:
                    raise ValidationError(_('The weight must be a number.'))
                if not weight.is_finite() or weight <= 0 or weight > 9999:
                    raise ValidationError(_('The weight must be more than 0.'))
            out.append({'paper_id': pid, 'position': pos, 'weight': weight})
        return sorted(out, key=lambda r: r['position'])


class FullExamSerializer(serializers.ModelSerializer):
    organization = serializers.PrimaryKeyRelatedField(queryset=Organization.objects.all(), required=False,
                                                      allow_null=True)
    papers = PaperLinksField(required=False)
    problem_count = serializers.SerializerMethodField()
    has_attempts = serializers.SerializerMethodField()

    class Meta:
        model = FullExam
        fields = ['id', 'title', 'exam_type', 'country', 'subject', 'year', 'sitting', 'organization',
                  'attempt_window_days', 'is_published', 'papers', 'problem_count', 'has_attempts', 'created_at', 'updated_at']
        read_only_fields = ['is_published', 'created_at', 'updated_at']

    def get_has_attempts(self, obj):
        known = getattr(obj, 'has_attempts_flag', None)
        return known if known is not None else obj.attempts.exists()

    def get_problem_count(self, obj):
        return len(full_exams.publish_problems(obj))

    def validate_attempt_window_days(self, v):
        if not 1 <= v <= 120:
            raise serializers.ValidationError(_('Choose between 1 and 120 days.'))
        return v


class FullExamViewSet(viewsets.ModelViewSet):
    serializer_class = FullExamSerializer
    permission_classes = ADMIN_PERMS
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = (FullExam.objects.select_related('organization')
              .annotate(has_attempts_flag=Exists(FullExamAttempt.objects.filter(full_exam=OuterRef('pk'))))
              .order_by('-year', 'subject', 'title', 'pk'))
        return exam_admin.scope(qs, self.request.user)

    def handle_exception(self, exc):
        if isinstance(exc, full_exams.FullExamError):
            return _error(exc)
        return super().handle_exception(exc)

    def list(self, request, *args, **kwargs):
        # Papers and their questions are loaded for the whole page at once; the
        # serializer otherwise asks for them exam by exam and paper by paper.
        page = self.paginate_queryset(self.filter_queryset(self.get_queryset()).prefetch_related('papers__paper'))
        full_exams.preload(page)
        return self.get_paginated_response(self.get_serializer(page, many=True).data)

    def _resolve_papers(self, links, org_id):
        rows = []
        for link in links:
            paper = ExamPaper.objects.filter(pk=link['paper_id']).first()
            if paper is None or paper.organization_id not in (None, org_id):
                raise ValidationError({'papers': _('Choose national papers or papers of this institution.')})
            if not paper.paper_role:
                raise ValidationError({'papers': _('Set the paper type (Objective, Essay / Theory or Alternative '
                                                   'to Practical) on "%(paper)s" first.')
                                       % {'paper': paper.paper_label or paper.title}})
            rows.append((paper, link))
        return rows

    def _save_papers(self, fe, rows):
        fe.papers.all().delete()
        FullExamPaper.objects.bulk_create([
            FullExamPaper(full_exam=fe, paper=paper, position=link['position'], role=paper.paper_role,
                          weight=link['weight']) for paper, link in rows])

    @staticmethod
    def _links_of(fe):
        return [{'paper_id': str(fp.paper_id), 'position': fp.position, 'weight': fp.weight}
                for fp in fe.papers.order_by('position')]

    @staticmethod
    def _same_links(fe, links):
        mine = [dict(link, paper_id=str(link['paper_id'])) for link in links]
        return mine == FullExamViewSet._links_of(fe)

    def _refuse_if_sat(self, fe, d, links):
        """Results, PDFs and start_next read the exam's papers by position, so
        once anyone has an attempt its papers, weights and identity are fixed
        (409 has_attempts). Title, window and publish state may still change."""
        if not fe.attempts.exists():
            return
        changed = any(f in d and d[f] != getattr(fe, f) for f in ('exam_type', 'subject', 'year'))
        if links is not None and not self._same_links(fe, links):
            changed = True
        if changed:
            exc = full_exams.FullExamError('has_attempts', 409)
            exc.text_key = 'has_attempts_update'
            raise exc

    def _audit(self, action_name, fe, before=None):
        record_admin_action(self.request.user, action_name, fe._meta.db_table, str(fe.pk), before=before,
                            after=FullExamSerializer(fe).data, request=self.request)

    @transaction.atomic
    def perform_create(self, serializer):
        d = serializer.validated_data
        org = exam_admin.organization_for_write(self.request.user, d.get('organization'))
        links = d.pop('papers', [])
        rows = self._resolve_papers(links, org.pk if org else None)
        fe = serializer.save(organization=org, created_by=self.request.user)
        self._save_papers(fe, rows)
        self._audit('FULL_EXAM_CREATE', fe)

    @transaction.atomic
    def perform_update(self, serializer):
        fe = serializer.instance
        d = serializer.validated_data
        org = fe.organization
        if exam_admin.is_platform(self.request.user) and 'organization' in d:
            org = d['organization']
        else:
            d.pop('organization', None)
        before = FullExamSerializer(fe).data
        links = d.pop('papers', None)
        self._refuse_if_sat(fe, d, links)
        if links is not None and self._same_links(fe, links):
            links = None   # unchanged: nothing to rewrite
        rows = None
        if links is not None:
            if fe.is_published:
                raise full_exams.FullExamError('published_locked')
            rows = self._resolve_papers(links, org.pk if org else None)
        fe = serializer.save(organization=org)
        if rows is not None:
            self._save_papers(fe, rows)
        self._audit('FULL_EXAM_UPDATE', fe, before=before)

    def perform_destroy(self, instance):
        before = FullExamSerializer(instance).data
        try:
            with transaction.atomic():
                instance.delete()
        except ProtectedError:
            raise full_exams.FullExamError('has_attempts')
        record_admin_action(self.request.user, 'FULL_EXAM_DELETE', instance._meta.db_table, str(instance.pk),
                            before=before, request=self.request)

    @action(detail=True, methods=['get'])
    def checklist(self, request, pk=None):
        fe = self.get_object()
        problems = full_exams.publish_problems(fe)
        return Response({'ready': not problems, 'problems': problems,
                         'messages': full_exams.problem_messages(fe, problems)})

    @action(detail=True, methods=['get'])
    def preview(self, request, pk=None):
        fe = self.get_object()
        return Response({'id': str(fe.pk), 'title': fe.title, 'papers': full_exams.preview(fe)})

    @action(detail=True, methods=['post'])
    def publish(self, request, pk=None):
        fe = full_exams.publish(self.get_object(), request.user, request=request)
        return Response(FullExamSerializer(fe).data)

    @action(detail=True, methods=['post'])
    def unpublish(self, request, pk=None):
        fe = full_exams.unpublish(self.get_object(), request.user, request=request)
        return Response(FullExamSerializer(fe).data)


@login_required
def full_exams_page(request):
    """/admin-tools/full-exams/: assemble papers into a full exam and publish it."""
    if not request.user.has_role_or_above('admin'):
        raise PermissionDenied
    return render(request, 'admin_tools/full_exams.html', {'is_platform': exam_admin.is_platform(request.user)})


# ── Candidates: catalog and start ───────────────────────────────────────

def _candidate_texts():
    return {'sign_in_required': _('Sign in to sit a full exam.'),
            'not_found': _('That exam was not found.'),
            'full_exam_needs_access': _('Full exams need an access code, a paid plan or your school\'s exam '
                                        'access. They are not part of the free trial.'),
            'exam_in_progress': _('Finish or submit the exam you have open before you start another.'),
            'attempt_closed': _('This exam attempt has ended.'),
            'previous_paper_active': _('Submit the paper you are sitting before you go on.'),
            'no_more_papers': _('You have sat every paper of this exam.'),
            'window_closed': _('The time allowed for this exam has passed. Papers not started are '
                               'marked "Not taken".'),
            'grant_revoked': _('The access used for this exam was withdrawn (for example after a refund), so '
                               'no more papers can be started.')}


def _candidate_error(code, http, extra=None):
    from .views import ERROR_MESSAGES
    detail = _candidate_texts().get(code) or ERROR_MESSAGES.get(code, code)
    return Response(dict({'detail': str(detail), 'status_code': http, 'error_type': code, 'errors': {}},
                         **(extra or {})), status=http)


@api_view(['GET'])
@permission_classes([AllowAny])
def full_exam_catalog(request):
    """Published full exams for the caller's tier (signed-out callers see
    platform-wide ones, to be asked to sign in on start)."""
    resp = Response({'results': full_exams.catalog(request.user)})
    resp['Cache-Control'] = 'private, no-store'
    return resp


@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([FullExamStartThrottle])
def full_exam_start(request, full_exam_id):
    """Start (or resume) paper 1 of a full exam. 201 = new attempt, 200 =
    the running attempt (`resumed`). One grant use for the whole exam."""
    user = request.user if getattr(request.user, 'is_authenticated', False) else None
    fe = FullExam.objects.filter(pk=full_exam_id).first()
    try:
        if user is None:
            raise full_exams.FullExamError('sign_in_required', 401)
        if fe is None:
            raise full_exams.FullExamError('not_found', 404)
        attempt, session, resumed = full_exams.start(user, fe, request=request)
    except full_exams.FullExamError as exc:
        return _candidate_error(exc.code, exc.status, exc.extra)
    except exam_sessions.SessionError as exc:
        return _candidate_error(exc.code, exc.http)
    body = {'attempt': full_exams.attempt_summary(attempt),
            'session': exam_sessions.state(session) if session is not None else None, 'resumed': resumed}
    return Response(body, status=status.HTTP_200_OK if resumed else status.HTTP_201_CREATED)


# ── Candidates: an attempt's page, next paper, stop ─────────────────────

def _own_attempt(request, attempt_id):
    """The caller's own attempt, else FullExamError not_found (404)."""
    attempt = (FullExamAttempt.objects.select_related('grant', 'full_exam')
               .filter(pk=attempt_id, user=request.user).first())
    if attempt is None:
        raise full_exams.FullExamError('not_found', 404)
    return attempt


def _attempt_body(attempt):
    sittings = {}
    for s in attempt.sittings.order_by('position', 'started_at'):
        sittings[s.position] = s   # the latest per position
    papers = []
    for fp in attempt.full_exam.papers.select_related('paper').order_by('position'):
        s = sittings.get(fp.position)
        papers.append({'position': fp.position, 'role': fp.role, 'paper_label': fp.paper.paper_label,
                       'title': fp.paper.title, 'minutes': full_exams.paper_minutes(attempt.full_exam, fp),
                       'not_taken': fp.position in (attempt.skipped_positions or []),
                       'session': None if s is None else {
                           'id': str(s.pk), 'kind': s.kind, 'status': s.status, 'started_at': s.started_at,
                           'submitted_at': s.submitted_at, 'deadline_at': s.deadline_at,
                           'total': s.total, 'answered': s.answered, 'correct': s.correct,
                           'percentage': None if s.kind == ExamSession.KIND_WRITTEN else f'{s.percentage}',
                       }})
    return {'attempt': full_exams.attempt_summary(attempt), 'full_exam': {
        'id': str(attempt.full_exam_id), 'title': attempt.full_exam.title, 'subject': attempt.full_exam.subject,
        'exam_type': attempt.full_exam.exam_type, 'year': attempt.full_exam.year},
        'papers': papers, 'next': full_exams.next_step(attempt)}


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def full_exam_attempt_detail(request, attempt_id):
    """The candidate's attempt: papers with their sittings, "Not taken"
    papers, and what they can do next. Ends the attempt lazily when its
    window has passed or its grant was revoked."""
    try:
        attempt = _own_attempt(request, attempt_id)
        full_exams._settle(attempt)
    except full_exams.FullExamError as exc:
        return _candidate_error(exc.code, exc.status, exc.extra)
    resp = Response(_attempt_body(attempt))
    resp['Cache-Control'] = 'private, no-store'
    return resp


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([FullExamStartThrottle])
def full_exam_attempt_next(request, attempt_id):
    """Open the next paper (never charged again). 201 + the new sitting."""
    try:
        attempt = _own_attempt(request, attempt_id)
        s = full_exams.start_next(request.user, attempt, request=request)
    except full_exams.FullExamError as exc:
        return _candidate_error(exc.code, exc.status, exc.extra)
    except exam_sessions.SessionError as exc:
        return _candidate_error(exc.code, exc.http)
    return Response({'attempt': full_exams.attempt_summary(attempt), 'session': exam_sessions.state(s)},
                    status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def full_exam_attempt_stop(request, attempt_id):
    """Stop here: papers not yet started are marked "Not taken"."""
    try:
        attempt = full_exams.stop(request.user, _own_attempt(request, attempt_id), request=request)
    except full_exams.FullExamError as exc:
        return _candidate_error(exc.code, exc.status, exc.extra)
    return Response(_attempt_body(attempt))


# ── Candidates: written sittings (services/written.py) ──────────────────

def _written_error(exc, session_id=None, user=None):
    extra = None
    if exc.http == 409 and session_id is not None:
        s = exam_sessions.owned_qs(user).filter(pk=session_id).first()
        extra = {'session': exam_sessions.state(s)} if s is not None else None
    return _candidate_error(exc.code, exc.http, extra)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def written_autosave(request, session_id):
    """Body: {answers: {"wa-<id>": {text}}, selected: [question numbers]}.
    -> the sitting's state. 409 deadline_passed once time is up."""
    try:
        s = exam_sessions.get_owned(request.user, session_id, request=request)
        if s.kind != ExamSession.KIND_WRITTEN:
            raise exam_sessions.SessionError('invalid_kind')
        s = written.save(s, request.data, request=request)
    except exam_sessions.SessionError as exc:
        return _written_error(exc, session_id, request.user)
    return Response(exam_sessions.state(s))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([WrittenPhotoThrottle])
def written_photo(request, session_id):
    """Multipart {key, photo}: a JPEG/PNG photo of a drawn or tabled answer.
    Sent by Auth.apiFetch / AlUpload.send (CLAUDE.md §0.1); scanned like the
    exam-bank paper uploads."""
    try:
        s = exam_sessions.get_owned(request.user, session_id, request=request)
        if s.kind != ExamSession.KIND_WRITTEN:
            raise exam_sessions.SessionError('invalid_kind')
        upload = request.FILES.get('photo') or request.FILES.get('file')
        row = written.save_photo(s, request.data.get('key'), upload, request=request)
    except exam_sessions.SessionError as exc:
        return _written_error(exc, session_id, request.user)
    return Response({'key': row.question_key, 'has_photo': True, 'saved_at': row.saved_at,
                     'photo_url': f'/api/v1/exam-bank/written-answers/{row.pk}/photo/'})


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def written_answer_photo(request, answer_id):
    """The photo of one written answer: its candidate, their markers and
    staff only (written.can_view_photo); 404 for everyone else."""
    row = WrittenAnswer.objects.select_related('session', 'session__user').filter(pk=answer_id).first()
    if row is None or not row.photo or not written.can_view_photo(request.user, row):
        raise Http404
    try:
        fh = row.photo.open('rb')
    except (FileNotFoundError, OSError):
        raise Http404
    ext = 'png' if written.photo_content_type(row) == 'image/png' else 'jpg'
    resp = FileResponse(fh, content_type=written.photo_content_type(row))
    resp['Content-Disposition'] = f'inline; filename="answer-{row.pk}.{ext}"'
    resp['X-Content-Type-Options'] = 'nosniff'
    resp['Cache-Control'] = 'private, no-store'
    return resp


# ── Candidates: pages ───────────────────────────────────────────────────

def role_labels() -> dict:
    return {'objective': _('Objective'), 'theory': _('Essay / Theory'), 'practical': _('Alternative to Practical')}


def hall_cards(user) -> list:
    """The catalog for the exam hall's "Full exams" section (server-rendered)."""
    labels = role_labels()
    cards = full_exams.catalog(user)
    for c in cards:
        for p in c['papers']:
            p['role_label'] = str(labels.get(p['role'], p['role']))
    return cards


def _paper_status(p) -> str:
    sess = p['session']
    if p['not_taken']:
        return _('Not taken')
    if sess is None:
        return _('Not started')
    if sess['status'] == ExamSession.STATUS_ACTIVE:
        return _('In progress')
    if sess['kind'] == ExamSession.KIND_WRITTEN:
        return _('Submitted. Marking is in progress.')
    return _('Submitted: %(correct)s of %(total)s correct (%(pct)s%%)') % {
        'correct': sess['correct'], 'total': sess['total'], 'pct': round(float(sess['percentage'] or 0))}


def _step_message(step) -> str:
    return str({'grant_revoked': _candidate_texts()['grant_revoked'],
                'window_closed': _candidate_texts()['window_closed'],
                'attempt_closed': _candidate_texts()['attempt_closed']}.get(step['reason'], ''))


@login_required
def full_exam_attempt_page(request, attempt_id):
    """/exams/full/<attempt_id>/: where a candidate sits each paper of a full
    exam in turn. Owner only (404 for anyone else). The objective paper runs
    in the exam hall; written papers run on this page."""
    attempt = (FullExamAttempt.objects.select_related('grant', 'full_exam')
               .filter(pk=attempt_id, user=request.user).first())
    if attempt is None:
        raise Http404
    try:
        full_exams._settle(attempt)
    except full_exams.FullExamError:
        raise Http404
    if attempt.status != FullExamAttempt.STATUS_IN_PROGRESS:
        return _result_page(request, attempt)
    body = _attempt_body(attempt)
    labels = role_labels()
    active = None
    for p in body['papers']:
        p['role_label'] = str(labels.get(p['role'], p['role']))
        p['status_label'] = str(_paper_status(p))
        if p['session'] and p['session']['status'] == ExamSession.STATUS_ACTIVE:
            active = p
    step = body['next']
    next_label = str(labels.get(step['role'], step['role'])) if step['role'] else ''
    ended = attempt.status != FullExamAttempt.STATUS_IN_PROGRESS
    resp = render(request, 'exams/full_exam.html', {
        'attempt': attempt, 'full_exam': attempt.full_exam, 'papers': body['papers'], 'step': step,
        'next_label': next_label, 'active': active, 'ended': ended,
        'step_message': _step_message(step) if not step['can_continue'] and step['reason'] != 'previous_paper_active' else '',
        'active_written': active if active and active['session']['kind'] == ExamSession.KIND_WRITTEN else None,
        'active_objective': active if active and active['session']['kind'] != ExamSession.KIND_WRITTEN else None,
        'page_config': {'attemptId': str(attempt.pk), 'sessionId': active['session']['id'] if active else '',
                        'kind': active['session']['kind'] if active else ''},
    })
    resp['Cache-Control'] = 'private, no-store'
    return resp


def paper_status_labels() -> dict:
    return {'final': _('Final'), 'provisional': _('Provisional — awaiting marker confirmation'),
            'not_taken': _('Not taken')}


def result_papers(attempt) -> list:
    """services/full_exams.result_detail with display labels."""
    roles, states = role_labels(), paper_status_labels()
    papers = full_exams.result_detail(attempt)
    for p in papers:
        p['role_label'] = str(roles.get(p['role'], p['role']))
        p['status_label'] = str(states[p['status']])
    return papers


def _result_page(request, attempt):
    """The finished attempt: per-paper marks and the combined result (spec §9)."""
    from .models import ResultCertificate
    papers = result_papers(attempt)
    complete = all(p['taken'] for p in papers) and not attempt.skipped_positions
    final = attempt.status == FullExamAttempt.STATUS_FINAL
    resp = render(request, 'exams/full_exam_result.html', {
        'attempt': attempt, 'full_exam': attempt.full_exam, 'papers': papers, 'complete': complete,
        'final': final, 'marking': attempt.status in (FullExamAttempt.STATUS_AWAITING,
                                                      FullExamAttempt.STATUS_PROVISIONAL),
        'certificate': ResultCertificate.objects.filter(full_attempt=attempt).first(),
        'can_certify': final and complete,
    })
    resp['Cache-Control'] = 'private, no-store'
    return resp


@login_required
def full_exam_result_pdf(request, attempt_id):
    """/exams/full/<attempt_id>/result.pdf: the result as a branded PDF.
    Owner only (404 for anyone else); ?inline=1 for the in-page preview."""
    from .services import reports
    attempt = (FullExamAttempt.objects.select_related('full_exam', 'user')
               .filter(pk=attempt_id, user=request.user).first())
    if attempt is None or attempt.status == FullExamAttempt.STATUS_IN_PROGRESS:
        raise Http404
    pdf = reports.full_exam_pdf(attempt, result_papers(attempt), request.user)
    stamp = f'{timezone.localtime(attempt.finished_at or attempt.started_at):%Y%m%d}'
    name = f'full-exam-{attempt.full_exam.exam_type}-{_slug(attempt.full_exam.subject)}-{stamp}.pdf'
    resp = HttpResponse(pdf, content_type='application/pdf')
    disp = 'inline' if request.GET.get('inline') == '1' else 'attachment'
    resp['Content-Disposition'] = f'{disp}; filename="{name}"'
    resp['X-Frame-Options'] = 'SAMEORIGIN'
    resp['Cache-Control'] = 'private, no-store'
    return resp


def _slug(s):
    return ''.join(c if c.isalnum() else '-' for c in str(s)).strip('-')[:40] or 'exam'


# ── Markers: the marking queue (services/written_marking.py) ────────────

def _marking_texts():
    return {'not_found': _('That script was not found, or it is not yours to mark.'),
            'not_a_marker': _('Only teachers and exam reviewers can mark written papers.'),
            'no_ai_mark': _('There is no AI mark to accept. Enter a mark.'),
            'comment_required': _('Add a comment saying why you changed the AI mark.'),
            'marks_out_of_range': _('The mark must be between 0 and the marks for this part.'),
            'bad_marks': _('Enter whole or half marks, for example 2 or 2.5.'),
            'bad_comment': _('The comment must be text.'),
            'already_final': _('This result is final, so its marks can no longer be changed.')}


def _marking_error(code, http):
    return Response({'detail': str(_marking_texts().get(code, code)), 'status_code': http, 'error_type': code,
                     'errors': {}}, status=http)


def _marker_or_403(request):
    tier, _org = written_marking.marker_tier(request.user)
    if tier is None:
        return None, _marking_error('not_a_marker', 403)
    return tier, None


def _no_store(resp):
    resp['Cache-Control'] = 'private, no-store'
    return resp


def _answer_body(row):
    return {'id': str(row.pk), 'status': row.status, 'final_marks': written_marking._fmt(row.final_marks),
            'marker_comment': row.marker_comment, 'marked_at': row.marked_at,
            'attempt_status': row.session.full_exam_attempt.status if row.session.full_exam_attempt_id else None}


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def marking_queue(request):
    """Scripts the caller may mark, oldest submission first."""
    _tier, err = _marker_or_403(request)
    if err:
        return err
    rows = written_marking.queue(request.user)
    return _no_store(Response({'count': len(rows), 'results': rows}))


def _markable_session(request, session_id):
    s = ExamSession.objects.select_related('full_exam_attempt__full_exam', 'user').filter(pk=session_id).first()
    if s is None or not written_marking.can_mark(request.user, s):
        raise written_marking.MarkingError('not_found', 404)
    return s


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def marking_script(request, session_id):
    """One script: question, scheme, model answer, text/photo, AI mark."""
    _tier, err = _marker_or_403(request)
    if err:
        return err
    try:
        s = _markable_session(request, session_id)
    except written_marking.MarkingError as exc:
        return _marking_error(exc.code, exc.status)
    return _no_store(Response(written_marking.script(request.user, s)))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([MarkingThrottle])
def marking_confirm(request, answer_id):
    """Body {marks?: number, comment?: str}. No marks = accept the AI mark."""
    _tier, err = _marker_or_403(request)
    if err:
        return err
    row = WrittenAnswer.objects.filter(pk=answer_id).first()
    data = request.data if isinstance(request.data, dict) else {}
    marks = data.get('marks')
    if marks == '':
        marks = None
    try:
        if row is None:
            raise written_marking.MarkingError('not_found', 404)
        row = written_marking.confirm(request.user, row, marks=marks, comment=data.get('comment') or '',
                                      request=request)
    except written_marking.MarkingError as exc:
        return _marking_error(exc.code, exc.status)
    row = WrittenAnswer.objects.select_related('session__full_exam_attempt').get(pk=row.pk)
    return _no_store(Response(_answer_body(row)))


@api_view(['POST'])
@permission_classes([IsAuthenticated])
@throttle_classes([MarkingThrottle])
def marking_confirm_all(request, session_id):
    """Accept the AI mark on every part of the script still waiting for a person."""
    _tier, err = _marker_or_403(request)
    if err:
        return err
    try:
        s = _markable_session(request, session_id)
        n = written_marking.confirm_all_ai(request.user, s, request=request)
    except written_marking.MarkingError as exc:
        return _marking_error(exc.code, exc.status)
    status_now = None
    if s.full_exam_attempt_id:
        status_now = FullExamAttempt.objects.filter(pk=s.full_exam_attempt_id).values_list('status', flat=True).first()
    return _no_store(Response({'confirmed': n, 'attempt_status': status_now}))


@login_required
def marking_page(request):
    """/exams/marking/: the queue, and with ?script=<session id> one script
    to mark. Teachers (their school's pupils) and exam reviewers / platform
    staff (candidates with no school, and overdue school scripts)."""
    tier, _org = written_marking.marker_tier(request.user)
    if tier is None:
        raise PermissionDenied
    script = None
    sid = parse_uuid(request.GET.get('script'))
    if sid is not None:
        s = (ExamSession.objects.select_related('full_exam_attempt__full_exam', 'user').filter(pk=sid).first())
        if s is None or not written_marking.can_mark(request.user, s):
            raise Http404
        script = written_marking.script(request.user, s)
    resp = render(request, 'exams/marking.html', {
        'queue': written_marking.queue(request.user) if script is None else [],
        'script': script, 'tier': tier, 'school_days': written_marking.school_days(),
    })
    return _no_store(resp)
