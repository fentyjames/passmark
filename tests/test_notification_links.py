"""Old notifications never link to pages that no longer exist."""
from pathlib import Path

import pytest

from apps.notifications.models import Notification
from apps.notifications.serializers import NotificationSerializer, live_action_url


@pytest.mark.parametrize('url', ['/chat/', '/chat/?to=1', '/teach/courses/biology/', '/my/finance/', '/certificates/'])
def test_links_to_retired_pages_are_dropped(url):
    assert live_action_url(url) == ''


@pytest.mark.parametrize('url', [
    '', '/settings/#sessions', '/billing/', '/reports/', '/family/', '/exams/practice/', '/exams/review/', '/pricing/?for=1',
    '/billing/refer/', '/teach/quizzes/', '/dashboard/', '/admin-tools/billing/#refund-requests', '/admin-tools/exam-bank/#review',
    '/admin-tools/users/6f0f2f0e-0b0e-4b7e-9d53-0d8a3a4c1f11/', '/exams/full/6f0f2f0e-0b0e-4b7e-9d53-0d8a3a4c1f11/',
    '/exams/progress/attempts/6f0f2f0e-0b0e-4b7e-9d53-0d8a3a4c1f11/', 'https://example.com/a',
])
def test_working_links_are_kept(url):
    assert live_action_url(url) == url


def test_serializer_hides_the_dead_link_but_keeps_the_notification():
    data = NotificationSerializer(Notification(title='New message', message='Hi', action_url='/chat/')).data
    assert data['action_url'] == '' and data['title'] == 'New message'


def test_page_does_not_build_links_to_retired_pages():
    html = (Path(__file__).resolve().parent.parent / 'templates/notifications/index.html').read_text(encoding='utf-8')
    for path in ('/chat/', '/certificates/', '/grades/', '/attendance/', "'/dashboard/' + objId"):
        assert path not in html, path
