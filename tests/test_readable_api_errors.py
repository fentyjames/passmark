"""API validation errors read as sentences, not Python reprs.

`utils.exceptions.custom_exception_handler` used to put `str(exc)` in
`detail`, so a page that showed it displayed
"{'institution_type': [ErrorDetail(string='\"\" is not a valid choice.', ...)]}".
Now `detail` is one translated sentence and `field_errors` keeps the
per-field messages; AlDialog.apiError() turns both into a friendly dialog.
The institution profile also accepts a blank type (the model allows it), so
an institution that never chose one can save its other details."""
import re
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIClient

from apps.accounts.models import Organization
from utils.exceptions import custom_exception_handler, readable_validation_message

ROOT = Path(__file__).resolve().parent.parent


def errors_of(serializer_cls, data):
    s = serializer_cls(data=data)
    assert not s.is_valid()
    return ValidationError(s.errors).detail


class Form(serializers.Serializer):
    institution_type = serializers.ChoiceField(choices=[('primary', 'Primary')])
    name = serializers.CharField()
    email = serializers.EmailField(required=False)


def test_invalid_choice_is_a_sentence():
    msg = readable_validation_message(errors_of(Form, {'institution_type': '', 'name': 'A'}))
    assert msg == 'Institution type: choose one of the options.'


def test_required_and_more_problems():
    msg = readable_validation_message(errors_of(Form, {'email': 'nope'}))
    assert msg == 'Institution type is required. (2 more problems)'


def test_other_messages_keep_their_text():
    msg = readable_validation_message(errors_of(Form, {'institution_type': 'primary', 'name': 'A', 'email': 'x'}))
    assert msg == 'Email: Enter a valid email address.'


@pytest.mark.parametrize('detail,expected', [
    (['Plain message.'], 'Plain message.'),
    ({'non_field_errors': ['Dates overlap.']}, 'Dates overlap.'),
    ({'detail': ['Send a JSON object.']}, 'Send a JSON object.'),
    ({'items': [{'qty': ['Too many.']}]}, 'Qty: Too many.'),
    ({}, 'Some of the details are not valid.'),
])
def test_shapes(detail, expected):
    assert readable_validation_message(ValidationError(detail).detail) == expected


def test_handler_detail_has_no_repr_and_keeps_field_errors():
    exc = ValidationError(errors_of(Form, {'institution_type': '', 'name': 'A'}))
    resp = custom_exception_handler(exc, {})
    assert 'ErrorDetail' not in resp.data['detail']
    assert resp.data['detail'] == 'Institution type: choose one of the options.'
    assert resp.data['field_errors']['institution_type'][0].code == 'invalid_choice'
    assert resp.data['error_type'] == 'ValidationError'


def read(rel):
    return (ROOT / rel).read_text(encoding='utf-8')


def test_dialog_shows_over_native_modals_and_keeps_escape():
    js = read('static/js/al-dialog.js')
    # mounted inside the open <dialog> (top layer), and Escape stops at the alert
    assert "dialog:modal" in js and 'host.appendChild(root)' in js
    assert 'e.stopPropagation()' in js


def test_auth_pages_load_the_dialog():
    auth = read('templates/accounts/auth_base.html')
    assert 'al-dialog.js?v=7' in auth and 'al-dialog.css' in auth


@pytest.mark.parametrize('rel,marker', [
    ('templates/accounts/register.html', 'AlDialog.apiError('),
    ('templates/accounts/profile.html', 'AlDialog.apiError('),
    ('templates/admin_tools/user_detail.html', 'AlDialog.apiError('),
    ('templates/admin_tools/users.html', 'AlDialog.apiError('),
    ('templates/admin_tools/sessions.html', 'AlDialog.apiError('),
    ('templates/admin_tools/security.html', 'AlDialog.apiError('),
    ('templates/admin_tools/system_config.html', 'AlDialog.apiError('),
    ('templates/admin_tools/billing.html', 'AlDialog.apiError('),
    ('templates/teach/quizzes.html', 'AlDialog.apiError('),
    ('static/js/library/manage.js', 'AlDialog.apiError('),
    ('static/js/finance/finance.js', 'Fin.fail('),
])
def test_forms_use_the_error_dialog(rel, marker):
    assert marker in read(rel)




def test_dialog_engine_wiring():
    js = read('static/js/al-dialog.js')
    assert 'apiError: apiError' in js and 'innerHTML' not in js
    assert "indexOf('ErrorDetail(')" in js
    assert 'al-dialog.js?v=7' in read('templates/base.html')
    # profile used to read the first *character* of `detail`
    assert "Object.values(d)[0]?.[0]" not in read('templates/accounts/profile.html')
