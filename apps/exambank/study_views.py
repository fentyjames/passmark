"""Study plan (/exams/plan/) and weekly leaderboard (/exams/leaderboard/): services/study.py."""
from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods

from .models import EXAM_TYPE_CHOICES
from .services import catalog, study


def _plan_error(code):
    """Translated per request (never at import time)."""
    return {
        'invalid_exam_type': lambda: _('Choose one of the exams open to your level.'),
        'invalid_date': lambda: _('Enter the exam date as a calendar date.'),
        'date_out_of_range': lambda: _('The exam date must be today or later, and within three years.'),
        'too_many_subjects': lambda: _('Choose at most %(n)s subjects.') % {'n': study.MAX_SUBJECTS},
        'invalid_goal': lambda: _('The daily goal must be between %(lo)s and %(hi)s questions.') % {
            'lo': study.MIN_GOAL, 'hi': study.MAX_GOAL},
    }.get(code, lambda: code)()


def _subject_options(user):
    from apps.accounts.levels import allowed_exam_types
    allowed = set(allowed_exam_types(user))
    labels = dict(EXAM_TYPE_CHOICES)
    out = []
    for e in catalog.catalog(user):
        if e['exam_type'] in allowed:
            out.append({'exam_type': e['exam_type'], 'label': labels.get(e['exam_type'], e['exam_type']),
                        'subjects': [s['subject'] for s in e['subjects']]})
    return out


@login_required
@require_http_methods(['GET', 'POST'])
def plan_page(request):
    plan = study.get_plan(request.user)
    error, field = '', ''
    form = None
    if request.method == 'POST':
        try:
            study.save_plan(request.user, request.POST)
        except study.PlanError as exc:
            error, field = _plan_error(exc.code), exc.field
            form = request.POST
        else:
            return redirect('/dashboard/' if request.POST.get('next') == 'dashboard' else '/exams/plan/?saved=1')
    options = _subject_options(request.user)
    from apps.accounts.levels import default_exam_type
    current = {
        'exam_type': (form.get('exam_type') if form else None) or (plan.exam_type if plan else default_exam_type(request.user)),
        'exam_date': (form.get('exam_date') if form else None) or (plan.exam_date.isoformat() if plan and plan.exam_date else ''),
        'subjects': (form.getlist('subjects') if form else None) or (plan.subjects if plan else []),
        'daily_goal': (form.get('daily_goal') if form else None) or (plan.daily_goal if plan else 20),
        'leaderboard_opt_in': (bool(form.get('leaderboard_opt_in')) if form else bool(plan and plan.leaderboard_opt_in)),
        'leaderboard_name': (form.get('leaderboard_name') if form else None) or (plan.leaderboard_name if plan else ''),
    }
    return render(request, 'exams/plan.html', {
        'saved': request.GET.get('saved') == '1' and not error,
        'plan': plan, 'today_plan': study.today_plan(request.user) if plan else None,
        'options': options, 'current': current, 'error': error, 'error_field': field,
        'min_goal': study.MIN_GOAL, 'max_goal': study.MAX_GOAL,
        'default_name': study.display_name(request.user, None),
    }, status=400 if error else 200)


@login_required
def leaderboard_page(request):
    scope = request.GET.get('scope', 'school')
    exam_type = str(request.GET.get('exam_type') or '').upper()
    board = study.leaderboard(request.user, scope=scope, exam_type=exam_type)
    return render(request, 'exams/leaderboard.html', {
        'board': board, 'exam_types': EXAM_TYPE_CHOICES,
    })
