"""
Custom Exception Handler for PassMark Online
"""
from rest_framework.views import exception_handler
from rest_framework.exceptions import ValidationError
from django.core.exceptions import PermissionDenied, ValidationError as DjangoValidationError
from django.http import Http404
from django.utils.translation import gettext as _, ngettext

_FIELDLESS = ('non_field_errors', 'detail', '__all__')


def _first_error(detail, path=()):
    """(path, message) of the first error in a (nested) ValidationError detail."""
    if isinstance(detail, dict):
        for key, value in detail.items():
            found = _first_error(value, path + (str(key),))
            if found:
                return found
    elif isinstance(detail, (list, tuple)):
        for value in detail:
            found = _first_error(value, path)
            if found:
                return found
    elif detail is not None and str(detail):
        return path, detail
    return None


def _count_errors(detail):
    if isinstance(detail, dict):
        return sum(_count_errors(v) for v in detail.values())
    if isinstance(detail, (list, tuple)):
        return sum(_count_errors(v) for v in detail)
    return 1 if detail is not None and str(detail) else 0


def readable_validation_message(detail):
    """One plain sentence for a ValidationError, e.g. "Institution type:
    choose one of the options." -- never the Python repr of the error dict.
    The full per-field detail stays in `field_errors`."""
    found = _first_error(detail)
    if not found:
        return _('Some of the details are not valid.')
    path, message = found
    field = next((p for p in reversed(path) if p not in _FIELDLESS and not p.isdigit()), None)
    code = getattr(message, 'code', '')
    if field:
        label = field.replace('_', ' ').strip().capitalize()
        if code in ('required', 'blank', 'null'):
            text = _('%(field)s is required.') % {'field': label}
        elif code == 'invalid_choice':
            text = _('%(field)s: choose one of the options.') % {'field': label}
        else:
            text = _('%(field)s: %(message)s') % {'field': label, 'message': str(message)}
    else:
        text = str(message)
    more = _count_errors(detail) - 1
    if more > 0:
        text = '%s %s' % (text, ngettext('(%(n)d more problem)', '(%(n)d more problems)', more) % {'n': more})
    return text


def custom_exception_handler(exc, context):
    """Custom exception handler with structured error format."""
    if isinstance(exc, DjangoValidationError):
        # Model/field validation escaping a view (e.g. a malformed UUID handed to
        # .filter(pk=...)) is bad input, not a server fault: answer 400, never 500.
        exc = ValidationError(detail=exc.messages)
    response = exception_handler(exc, context)

    if response is not None:
        error_data = {
            'detail': (readable_validation_message(exc.detail) if isinstance(exc, ValidationError)
                       else str(exc)),
            'status_code': response.status_code,
        }

        if isinstance(exc, ValidationError):
            error_data['error_type'] = 'ValidationError'
            if hasattr(exc, 'detail'):
                if isinstance(exc.detail, dict):
                    error_data['field_errors'] = exc.detail
                else:
                    error_data['field_errors'] = {'non_field_errors': exc.detail}
        elif getattr(exc, 'default_code', None) == 'pin_waiting':
            error_data['error_type'] = 'pin_waiting'
        elif isinstance(exc, PermissionDenied):
            error_data['error_type'] = 'PermissionDenied'
        elif isinstance(exc, Http404):
            error_data['error_type'] = 'NotFound'
        elif getattr(exc, 'error_type', None) in ('UploadBlocked', 'ScanUnavailable', 'EnrollmentRequired',
                                                   'PaymentRequired', 'EnrollmentPending', 'IdentityRequired',
                                                   'AdmissionInfoRequired', 'AdmissionRejected'):
            error_data['error_type'] = exc.error_type
        else:
            error_data['error_type'] = exc.__class__.__name__
        # Structured context a client needs to act on the error (e.g. which
        # course page to send a locked-out learner to).
        if isinstance(getattr(exc, 'extra', None), dict):
            error_data.update(exc.extra)

        response.data = error_data

    return response
