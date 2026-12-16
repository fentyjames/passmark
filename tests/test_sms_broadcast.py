"""SMS alerts to many users at once (System maintenance, public holiday, or a
custom short text) from /admin-tools/sms/."""
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import User
from apps.notifications import broadcast
from apps.notifications.models import SmsMessage

from .test_sms_smsgate import smsgate  # noqa: F401  (fixture)

pytestmark = pytest.mark.django_db
URL = '/api/v1/sms/broadcast/'


@pytest.fixture
def people(settings):
    settings.SMS_REQUIRE_VERIFIED = False

    def mk(email, phone='', role='student', opted_in=True, active=True):
        return User.objects.create_user(email=email, password='pass12345', role=role, phone=phone,
                                        sms_notifications=opted_in, is_active=active)
    return {
        'ann': mk('ann@x.test', '+23276100001'),
        'ben': mk('ben@x.test', '+23276100002', opted_in=False),
        'cat': mk('cat@x.test', '+23276100003', role='parent'),
        'dup': mk('dup@x.test', '+23276100001'),               # same number as ann
        'nophone': mk('np@x.test'),
        'gone': mk('gone@x.test', '+23276100009', active=False),
    }


@pytest.fixture
def api():
    admin = User.objects.create_user(email='bc-sa@x.test', password='pass12345', role='superadmin')
    client = APIClient()
    client.force_authenticate(admin)
    return client


@pytest.fixture(autouse=True)
def no_background_sending(monkeypatch):
    started = []
    monkeypatch.setattr(broadcast, '_start_sending', lambda ref: started.append(ref))
    return started


def test_preview_counts_without_sending(smsgate, people, api):  # noqa: F811
    res = api.post(URL, {'audience': 'all', 'text': 'PassMark Online: maintenance tonight.',
                         'dry_run': True}, format='json')
    assert res.status_code == 200, res.data
    d = res.json()
    # ann + cat opted in (dup shares ann's number); ben opted out; no-phone and inactive skipped.
    assert d['recipients'] == 2 and d['opted_out'] == 1 and d['without_number'] >= 1
    assert d['segments'] == 1
    assert SmsMessage.objects.count() == 0


def test_service_notice_also_reaches_people_who_turned_sms_off(smsgate, people, api):  # noqa: F811
    d = api.post(URL, {'audience': 'all', 'text': 'Maintenance', 'service_notice': True,
                       'dry_run': True}, format='json').json()
    assert d['recipients'] == 3 and d['opted_out'] == 0


def test_audiences(smsgate, people, api):  # noqa: F811
    from apps.exambank.models import ExamAccessGrant
    from django.utils import timezone
    ExamAccessGrant.objects.create(user=people['cat'], source='staff', starts_at=timezone.now())
    cand = api.post(URL, {'audience': 'candidates', 'text': 'x', 'service_notice': True,
                          'dry_run': True}, format='json').json()
    cust = api.post(URL, {'audience': 'customers', 'text': 'x', 'service_notice': True,
                          'dry_run': True}, format='json').json()
    assert cand['recipients'] == 2          # ann/dup (one number) + ben; cat is a parent
    assert cust['recipients'] == 1          # only cat holds a grant


def test_send_queues_one_text_per_number_and_is_logged(smsgate, people, api, no_background_sending,  # noqa: F811
                                                       django_capture_on_commit_callbacks):
    preview = api.post(URL, {'audience': 'all', 'text': 'Holiday: closed Monday.', 'dry_run': True},
                       format='json').json()
    with django_capture_on_commit_callbacks(execute=True):
        res = api.post(URL, {'audience': 'all', 'text': 'Holiday: closed Monday.',
                             'confirm_count': preview['recipients'], 'request_id': 'req-1'}, format='json')
    assert res.status_code == 201, res.data
    d = res.json()
    assert d['queued'] == 2 and d['reference'].startswith('ALERT-')
    msgs = SmsMessage.objects.filter(reference=d['reference'])
    assert msgs.count() == 2 and set(msgs.values_list('purpose', flat=True)) == {'announcement'}
    assert sorted(msgs.values_list('phone', flat=True)) == ['+23276100001', '+23276100003']
    assert no_background_sending == [d['reference']]
    # A double click with the same request id does not text anyone twice.
    again = api.post(URL, {'audience': 'all', 'text': 'Holiday: closed Monday.',
                           'confirm_count': 2, 'request_id': 'req-1'}, format='json')
    assert again.status_code == 201 and SmsMessage.objects.count() == 2
    from apps.accounts.models import AuditLog
    assert AuditLog.objects.filter(action='SMS_BROADCAST').exists()


def test_send_refuses_when_the_audience_changed_since_preview(smsgate, people, api):  # noqa: F811
    res = api.post(URL, {'audience': 'all', 'text': 'x', 'confirm_count': 99}, format='json')
    assert res.status_code == 409 and res.json()['error_type'] == 'recipients_changed'
    assert SmsMessage.objects.count() == 0


def test_send_refuses_more_than_the_hourly_limit_allows(smsgate, people, api, settings):  # noqa: F811
    settings.SMS_GLOBAL_PER_HOUR = 1
    res = api.post(URL, {'audience': 'all', 'text': 'x', 'confirm_count': 2}, format='json')
    assert res.status_code == 409 and res.json()['error_type'] == 'over_hourly_limit'
    assert 'hour' in res.json()['detail']
    assert SmsMessage.objects.count() == 0


@pytest.mark.parametrize('text, code', [('', 'text_required'), ('x' * 307, 'text_too_long')])
def test_text_is_checked(smsgate, people, api, text, code):  # noqa: F811
    res = api.post(URL, {'audience': 'all', 'text': text, 'dry_run': True}, format='json')
    assert res.status_code == 400 and res.json()['error_type'] == code


def test_segments_count():
    assert broadcast.segments('a' * 160) == 1 and broadcast.segments('a' * 161) == 2
    assert broadcast.segments('ɛ' * 70) == 1 and broadcast.segments('ɛ' * 71) == 2
    assert broadcast.segments('Café ' * 30) == 1      # é is in the GSM alphabet


def test_refused_when_sms_is_off(people, api, settings):
    settings.SMS_BACKEND = 'disabled'
    res = api.post(URL, {'audience': 'all', 'text': 'x', 'dry_run': True}, format='json')
    assert res.status_code == 503 and res.json()['error_type'] == 'sms_disabled'


def test_superadmin_only(smsgate, people):  # noqa: F811
    admin = User.objects.create_user(email='bc-a@x.test', password='pass12345', role='teacher')
    client = APIClient()
    client.force_authenticate(admin)
    assert client.post(URL, {'audience': 'all', 'text': 'x', 'dry_run': True},
                       format='json').status_code == 403
