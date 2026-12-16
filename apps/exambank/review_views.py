"""Review list (missed questions, spaced review, bookmarks): services/review.py.

Page:  /exams/review/
API:   GET  /api/v1/exam-bank/review/?tab=due|all|bookmarked|mastered&exam_type=&subject=
       POST /api/v1/exam-bank/review/bookmark/  {question_id | key, bookmarked}
       POST /api/v1/exam-bank/review/dismiss/   {question_id | key}
A review drill is an ordinary practice sitting: POST sessions/ {kind: 'review', mode: 'practice',
exam_type, subject, count}.
"""
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .models import EXAM_TYPES
from .services import review

TABS = ('due', 'all', 'bookmarked', 'mastered')

ERRORS = {
    'invalid_question': 'That question could not be found.',
    'not_found': 'That question is not in your review list.',
}


def _err(exc: review.ReviewError):
    from django.utils.translation import gettext as _
    return Response({'detail': _(ERRORS.get(exc.code, exc.code)), 'error_type': exc.code,
                     'status_code': exc.http, 'errors': {}}, status=exc.http)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def review_list(request):
    tab = request.query_params.get('tab', 'due')
    tab = tab if tab in TABS else 'due'
    exam_type = str(request.query_params.get('exam_type') or '').upper()
    exam_type = exam_type if exam_type in EXAM_TYPES else ''
    subject = str(request.query_params.get('subject') or '').strip()[:100]
    return Response({
        'summary': review.summary(request.user),
        'tab': tab,
        'results': review.card_rows(request.user, tab=tab, exam_type=exam_type, subject=subject),
    })


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def review_bookmark(request):
    try:
        card = review.set_bookmark(request.user, request.data)
    except review.ReviewError as exc:
        return _err(exc)
    return Response({'question_id': str(card.question_id), 'bookmarked': card.is_bookmarked})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def review_dismiss(request):
    try:
        card = review.dismiss(request.user, request.data)
    except review.ReviewError as exc:
        return _err(exc)
    return Response({'question_id': str(card.question_id), 'in_review': card.in_review},
                    status=status.HTTP_200_OK)


@login_required
def review_page(request):
    return render(request, 'exams/review.html', {'summary': review.summary(request.user)})
