"""Web push: VAPID + aes128gcm (apps/notifications/webpush.py), subscriptions and fan-out (push.py)."""
import hashlib
import hmac
import json
from unittest import mock

import pytest
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.analytics.models import SystemSecret
from apps.notifications import push, webpush
from apps.notifications.models import NotificationPreference, PushSubscription
from apps.notifications.services import dispatch_alert

pytestmark = pytest.mark.django_db
ENDPOINT = 'https://fcm.googleapis.com/fcm/send/abc123'


def _browser_keys():
    priv = ec.generate_private_key(ec.SECP256R1())
    auth = b'0123456789abcdef'
    return priv, webpush.b64u(webpush.public_raw(priv)), webpush.b64u(auth), auth


def _decrypt(body, ua_priv, auth):
    """What the browser does (RFC 8291 / RFC 8188), written independently of encrypt()."""
    salt, rs, idlen = body[:16], int.from_bytes(body[16:20], 'big'), body[20]
    as_pub = body[21:21 + idlen]
    ct = body[21 + idlen:]
    assert rs == 4096 and idlen == 65
    ecdh = ua_priv.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_pub))
    ua_pub = webpush.public_raw(ua_priv)

    def hkdf(salt_, ikm, info, n):
        prk = hmac.new(salt_, ikm, hashlib.sha256).digest()
        return hmac.new(prk, info + b'\x01', hashlib.sha256).digest()[:n]
    ikm = hkdf(auth, ecdh, b'WebPush: info\x00' + ua_pub + as_pub, 32)
    cek = hkdf(salt, ikm, b'Content-Encoding: aes128gcm\x00', 16)
    nonce = hkdf(salt, ikm, b'Content-Encoding: nonce\x00', 12)
    plain = AESGCM(cek).decrypt(nonce, ct, None)
    assert plain.endswith(b'\x02')
    return plain[:-1]


@pytest.fixture
def student(db):
    return get_user_model().objects.create_user(email='push@example.com', password='Str0ng!pass-x',
                                                role='student', status='active')


def _subscribe(user, endpoint=ENDPOINT):
    _priv, p256dh, auth_b64, _auth = _browser_keys()
    return push.subscribe(user, {'endpoint': endpoint, 'keys': {'p256dh': p256dh, 'auth': auth_b64}})


def test_encrypt_round_trips_to_the_browser():
    ua_priv, p256dh, auth_b64, auth = _browser_keys()
    payload = json.dumps({'title': 'Hi', 'body': 'Exam tomorrow'}).encode()
    assert _decrypt(webpush.encrypt(payload, p256dh, auth_b64), ua_priv, auth) == payload


def test_vapid_key_is_stored_encrypted_and_reused_and_jwt_verifies():
    webpush._cache.clear()
    pub = webpush.public_key_b64()
    row = SystemSecret.objects.get(key=webpush.SECRET_KEY_NAME)
    assert pub.encode() not in bytes(row.ciphertext)
    webpush._cache.clear()
    assert webpush.public_key_b64() == pub                    # re-read from the encrypted row

    hdr = webpush.vapid_header(ENDPOINT)
    token, k = hdr[len('vapid t='):].split(', k=')
    assert k == pub
    head, body, sig = token.split('.')
    claims = json.loads(webpush.b64u_decode(body))
    assert claims['aud'] == 'https://fcm.googleapis.com' and claims['sub'].startswith(('https://', 'mailto:'))
    raw = webpush.b64u_decode(sig)
    pubkey = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), webpush.b64u_decode(pub))
    pubkey.verify(encode_dss_signature(int.from_bytes(raw[:32], 'big'), int.from_bytes(raw[32:], 'big')),
                  f'{head}.{body}'.encode(), ec.ECDSA(hashes.SHA256()))


@pytest.mark.parametrize('url,ok', [
    (ENDPOINT, True),
    ('https://updates.push.services.mozilla.com/wpush/v2/x', True),
    ('https://web.push.apple.com/abc', True),
    ('https://db5p.notify.windows.com/w/?token=x', True),
    ('http://fcm.googleapis.com/fcm/send/x', False),
    ('https://evil.example/fcm.googleapis.com', False),
    ('https://fcm.googleapis.com.evil.example/x', False),
    ('https://user:pw@fcm.googleapis.com/x', False),
    ('https://169.254.169.254/latest/meta-data', False),
])
def test_only_known_push_services_are_accepted(url, ok):
    assert webpush.endpoint_allowed(url) is ok


def test_subscribe_api_validates_and_unsubscribes(student):
    c = APIClient()
    c.force_authenticate(student)
    assert c.get('/api/v1/push/key/').json()['public_key']
    _priv, p256dh, auth_b64, _a = _browser_keys()
    bad = c.post('/api/v1/push/subscribe/', {'endpoint': 'https://evil.example/x',
                                             'keys': {'p256dh': p256dh, 'auth': auth_b64}}, format='json')
    assert bad.status_code == 400 and bad.json()['error_type'] == 'push_endpoint_not_allowed'
    bad = c.post('/api/v1/push/subscribe/', {'endpoint': ENDPOINT, 'keys': {'p256dh': 'xx', 'auth': auth_b64}},
                 format='json')
    assert bad.json()['error_type'] == 'push_bad_keys'
    ok = c.post('/api/v1/push/subscribe/', {'endpoint': ENDPOINT, 'keys': {'p256dh': p256dh, 'auth': auth_b64}},
                format='json')
    assert ok.status_code == 201 and PushSubscription.objects.filter(user=student, is_active=True).count() == 1
    c.post('/api/v1/push/unsubscribe/', {'endpoint': ENDPOINT}, format='json')
    assert not PushSubscription.objects.filter(user=student, is_active=True).exists()
    assert APIClient().get('/api/v1/push/key/').status_code in (401, 403)


def _resp(code):
    return mock.Mock(status_code=code)


def test_dispatch_alert_pushes_once_and_gone_devices_are_dropped(student, django_capture_on_commit_callbacks):
    _subscribe(student)
    with mock.patch('apps.core.outbound.safe_request', return_value=_resp(201)) as sent:
        with django_capture_on_commit_callbacks(execute=True):
            dispatch_alert(student, notification_type='system', title='Results ready', message='You scored 80%',
                           action_url='/reports/', idempotency_key='push-test-1')
        with django_capture_on_commit_callbacks(execute=True):
            dispatch_alert(student, notification_type='system', title='Results ready', message='dup',
                           idempotency_key='push-test-1')
    assert sent.call_count == 1
    args, kwargs = sent.call_args
    assert args == ('POST', ENDPOINT)
    assert kwargs['headers']['Content-Encoding'] == 'aes128gcm' and kwargs['headers']['Authorization'].startswith('vapid ')

    with mock.patch('apps.core.outbound.safe_request', return_value=_resp(410)):
        with django_capture_on_commit_callbacks(execute=True):
            dispatch_alert(student, notification_type='system', title='Again', message='x')
    assert not PushSubscription.objects.filter(user=student, is_active=True).exists()


def test_push_preference_off_sends_nothing(student, django_capture_on_commit_callbacks):
    _subscribe(student)
    NotificationPreference.objects.update_or_create(user=student, defaults={'push_exam_alerts': False})
    with mock.patch('apps.core.outbound.safe_request', return_value=_resp(201)) as sent:
        with django_capture_on_commit_callbacks(execute=True):
            dispatch_alert(student, notification_type='system', title='T', message='m')
    assert sent.call_count == 0


def test_payload_never_points_off_site(student):
    from apps.notifications.models import Notification
    note = Notification.objects.create(recipient=student, notification_type='system', title='T', message='m',
                                       action_url='https://evil.example/')
    assert push.payload_for(note)['url'] == '/notifications/'


def test_evening_study_reminder_pushes_once_per_day(student, django_capture_on_commit_callbacks):
    from datetime import date, timedelta
    from apps.exambank.models import StudyPlan
    from apps.exambank.services import study
    from apps.notifications.models import Notification

    today = date(2026, 12, 16)
    StudyPlan.objects.create(user=student, exam_type='WASSCE', daily_goal=20)
    _subscribe(student)
    with mock.patch('apps.core.outbound.safe_request', return_value=_resp(201)) as sent, \
            mock.patch.object(study, 'activity', return_value={today - timedelta(days=1): 12}):
        with django_capture_on_commit_callbacks(execute=True):
            assert study.send_study_reminders(today=today) == 1
        with django_capture_on_commit_callbacks(execute=True):
            assert study.send_study_reminders(today=today) == 0       # idempotent per day
    assert sent.call_count == 1
    note = Notification.objects.get(recipient=student)
    assert '1-day streak' in note.title and note.delivered_via_sms is False

    with mock.patch.object(study, 'activity', return_value={today + timedelta(days=1): 3}):
        assert study.send_study_reminders(today=today + timedelta(days=1)) == 0   # practised already


def test_study_reminders_are_scheduled():
    from config.celery import PLATFORM_PERIODIC_TASKS
    assert PLATFORM_PERIODIC_TASKS['study-reminders'][0] == 'apps.exambank.tasks.send_study_reminders_task'
