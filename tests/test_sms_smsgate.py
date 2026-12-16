"""SMSGate (SMS Gateway for Android) backend: texts go out through the SIM of
an Android phone running the SMSGate app (cloud mode).

API: POST https://api.sms-gate.app/3rdparty/v1/messages, HTTP Basic auth with
the app's username/password, JSON {"phoneNumbers": [...], "textMessage": {"text": ...}};
202 + {"id": ...} means the phone has the message.
"""
import base64
import json

import pytest
import requests
from django.core.exceptions import ValidationError

from apps.core import runtime_config
from apps.notifications import sms
from apps.notifications.models import SmsMessage

pytestmark = pytest.mark.django_db


class _Resp:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body

    def json(self):
        if self._body is None:
            raise ValueError('no json')
        return self._body


@pytest.fixture
def smsgate(settings, monkeypatch):
    settings.SMS_BACKEND = 'smsgate'
    settings.SMS_HTTP_URL = ''
    monkeypatch.setattr(sms, '_api_key', lambda: 'GATEUSER:gate-pass-123')
    calls = []

    def fake_post(url, data=None, headers=None, timeout=None, allow_redirects=True):
        calls.append({'url': url, 'body': json.loads(data), 'headers': headers,
                      'allow_redirects': allow_redirects})
        return fake_post.response
    fake_post.response = _Resp(202, {'id': 'gw-123', 'state': 'Pending'})
    monkeypatch.setattr(requests, 'post', fake_post)
    return fake_post, calls


def test_smsgate_is_a_valid_gateway_choice():
    assert runtime_config.SECTIONS['sms']['fields']['backend']('smsgate') == 'smsgate'
    with pytest.raises(ValidationError):
        runtime_config.SECTIONS['sms']['fields']['backend']('carrier-pigeon')


def test_smsgate_posts_to_cloud_api_with_basic_auth(smsgate):
    fake_post, calls = smsgate
    backend = sms.get_backend()
    assert backend.name == 'smsgate' and backend.enabled
    res = backend.send('+23276123456', 'PassMark Online: code ABCDE-FGH23', 'ref-1')
    assert res.ok and res.status == SmsMessage.STATUS_ACCEPTED and res.provider_message_id == 'gw-123'
    call = calls[0]
    assert call['url'] == 'https://api.sms-gate.app/3rdparty/v1/messages'
    assert call['body'] == {'phoneNumbers': ['+23276123456'],
                            'textMessage': {'text': 'PassMark Online: code ABCDE-FGH23'}}
    expected = 'Basic ' + base64.b64encode(b'GATEUSER:gate-pass-123').decode()
    assert call['headers']['Authorization'] == expected
    assert call['allow_redirects'] is False


def test_smsgate_errors_are_classified(smsgate, monkeypatch):
    fake_post, _ = smsgate
    backend = sms.get_backend()
    fake_post.response = _Resp(401, {'message': 'Unauthorized'})
    res = backend.send('+23276123456', 'x', 'r')
    assert not res.ok and not res.transient and res.error == 'http_401'
    fake_post.response = _Resp(503)
    assert sms.get_backend().send('+23276123456', 'x', 'r').transient
    monkeypatch.setattr(sms, '_api_key', lambda: 'no-colon-here')
    res = sms.get_backend().send('+23276123456', 'x', 'r')
    assert not res.ok and res.error == 'smsgate_credentials_missing'


@pytest.mark.parametrize('item, base', [
    ('Sierra Leone 5-Exam Attempt Pack', 'http://127.0.0.1:8007'),
    ('A very long plan name for the whole WASSCE and BECE season with extras', 'https://passmark.online'),
    ('Pack', 'https://a-very-long-school-domain-name.example.edu.sl'),
])
def test_voucher_sms_fits_one_message(item, base):
    """One SMS is 160 characters; a longer text is billed as two (and from a
    foreign SIM, as two international messages)."""
    from apps.exambank.services.code_delivery import voucher_sms_text
    text = voucher_sms_text('TBKZ2-T8Q2S', item, f'{base}/pricing/?code=TBKZ2-T8Q2S', base, 'PMV-20261215-E2BA01B9')
    assert len(text) <= 160, (len(text), text)
    assert 'PMV-20261215-E2BA01B9' in text
    assert text.isascii()
    # The code sits alone on its own line, without the dash, so one tap or
    # long-press selects all of it (a dash splits the word when selecting).
    assert 'TBKZ2T8Q2S' in text.splitlines()


@pytest.mark.parametrize('pasted', ['TBKZ2T8Q2S', 'TBKZ2-T8Q2S', 'tbkz2t8q2s', ' TBKZ2 T8Q2S ',
                                    'TBKZ2T8Q2S.', '"TBKZ2T8Q2S"', 'TBKZ2T8Q2S,\n'])
def test_pasted_code_variants_normalise_to_the_code(pasted):
    from apps.exambank.services.access_codes import normalise
    assert normalise(pasted) == 'TBKZ2T8Q2S'


def test_hourly_limit_is_reported_as_the_limit_not_the_gateway(smsgate, settings):
    from rest_framework.test import APIClient

    from apps.accounts.models import User
    settings.SMS_PER_RECIPIENT_PER_HOUR = 1
    admin = User.objects.create_user(email='sa2@x.test', password='pass12345', role='superadmin')
    api = APIClient()
    api.force_authenticate(admin)
    sold = api.post('/api/v1/exam-bank/codes/', {
        'code_category': 'exam', 'code_type': 'limited', 'sale_status': 'sold', 'sale_price': '20.00',
        'payment_method': 'cash', 'buyer_phone': '+905449893788', 'send_to_buyer': True}, format='json')
    assert sold.data['delivery']['sms'] == 'sent'
    res = api.post(f"/api/v1/exam-bank/codes/{sold.data['id']}/send/", {}, format='json')
    assert res.status_code == 503 and res.json()['channels']['sms'] == 'rate_limited'
    assert 'hourly SMS limit' in res.json()['detail']
    assert 'gateway' not in res.json()['detail'].lower()


def test_voucher_sms_goes_out_through_smsgate_straight_away(smsgate, settings):
    """Selling a card to a buyer with a phone number texts the code at once."""
    from rest_framework.test import APIClient

    from apps.accounts.models import User
    _, calls = smsgate
    admin = User.objects.create_user(email='sa@x.test', password='pass12345', role='superadmin')
    api = APIClient()
    api.force_authenticate(admin)
    sold = api.post('/api/v1/exam-bank/codes/', {
        'code_category': 'exam', 'code_type': 'limited', 'sale_status': 'sold', 'sale_price': '20.00',
        'payment_method': 'orange_money', 'buyer_phone': '+23276123456', 'send_to_buyer': True}, format='json')
    assert sold.status_code == 201
    assert sold.data['delivery']['sms'] == 'sent'
    assert calls and sold.data['code'] in calls[0]['body']['textMessage']['text']
    msg = SmsMessage.objects.get(purpose='voucher')
    assert msg.status == SmsMessage.STATUS_ACCEPTED and msg.provider == 'smsgate'
    assert sold.data['code'] not in msg.body_preview
