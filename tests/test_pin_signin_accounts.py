import re
from datetime import timedelta

import pytest
from django.core import mail
from django.core.exceptions import ValidationError
from django.utils import timezone

from apps.accounts import pin_accounts as pa
from apps.accounts.models import User
from apps.accounts.user_admin import request_password_reset
from apps.core import mailer

pytestmark = pytest.mark.django_db


def test_create_pin_child_has_no_real_email():
    user, pin = pa.create_pin_child(first_name='Aminata', last_name='Kamara', organization=None)
    assert user.email == f'{user.username}@pin.invalid'
    assert user.pin_login and user.role == 'student' and user.status == 'active'
    assert user.check_password(pin)
    assert len(pin) == 6 and pin.isdigit()


def test_username_pattern_and_uniqueness():
    a, _p = pa.create_pin_child(first_name='Aminata', last_name='Kamara', organization=None)
    b, _p = pa.create_pin_child(first_name='Aminata', last_name='Kamara', organization=None)
    assert (a.username, b.username) == ('aminata.k', 'aminata.k2')


def test_username_from_non_ascii_names():
    assert pa.generate_username('Ọ lá'.replace(' ', ''), 'Adébáyọ̀') == 'ola.a'
    assert re.match(r'^student\d+$', pa.generate_username('محمد', ''))


def test_validate_child_pin_refuses_weak():
    for bad in ('111111', '123456', '654321', '12345', '12a456'):
        with pytest.raises(ValidationError):
            pa.validate_child_pin(bad)
    pa.validate_child_pin('402917')


def test_pin_child_locks_for_15_minutes():
    child, _p = pa.create_pin_child(first_name='Ada', last_name='Bo', organization=None)
    for _i in range(5):
        child.record_failed_login()
    assert timedelta(minutes=14) < child.locked_until - timezone.now() <= timedelta(minutes=15)
    other = User.objects.create_user(email='s@example.com', password='x-Pass-123!',
                                     first_name='S', last_name='T', role='student')
    for _i in range(5):
        other.record_failed_login()
    assert timedelta(minutes=29) < other.locked_until - timezone.now() <= timedelta(minutes=30)


def test_mailer_never_sends_to_pin_placeholder():
    mailer.send('s', 'b', ['x@pin.invalid'])
    assert mail.outbox == []
    mailer.send('s', 'b', ['x@pin.invalid', 'real@example.com'])
    assert len(mail.outbox) == 1 and mail.outbox[0].to == ['real@example.com']


def test_password_reset_request_for_pin_child_sends_nothing():
    child, _p = pa.create_pin_child(first_name='Ada', last_name='Bo', organization=None)
    request_password_reset(child.email)
    assert mail.outbox == []
