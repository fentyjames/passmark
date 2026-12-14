"""The waiting gate: a PIN child who joined with a class code but has not been
accepted by a teacher may sign in, but can reach nothing except their own status
and the waiting page.

Enforced in three places that all call `is_waiting_child`: the DRF authentication
classes (API), `PinWaitingPageMiddleware` (HTML pages) and the Channels JWT
middleware (WebSockets).
"""
from django.utils.translation import gettext_lazy as _
from rest_framework.exceptions import PermissionDenied

API_ALLOW = ('/api/v1/auth/', '/api/v1/join/')
API_DENY = ('/api/v1/auth/register/',)
# A waiting child may read their own profile, not change it.
API_ALLOW_READ = ('/api/v1/users/me/',)
PAGE_ALLOW = ('/join/', '/login/', '/logout/', '/static/', '/jsi18n/', '/sw.js', '/offline/')
WAITING_PAGE = '/join/waiting/'


class PinWaiting(PermissionDenied):
    default_detail = _('Your teacher has not accepted you into the class yet.')
    default_code = 'pin_waiting'


def is_waiting_child(user):
    """True for a PIN child no teacher has ever placed in a class
    (`pin_accepted_at` is set by class_enrolment.place_in_class). No query, so
    deleting a class or a school year never sends an accepted child back."""
    if not getattr(user, 'is_authenticated', False) or not getattr(user, 'pin_login', False):
        return False
    return getattr(user, 'pin_accepted_at', None) is None


def enforce_api(request, user):
    """Raise PinWaiting for a waiting child calling anything outside API_ALLOW."""
    if not getattr(user, 'pin_login', False):
        return
    path = request.path
    if path.startswith(API_ALLOW) and not path.startswith(API_DENY):
        return
    if path.startswith(API_ALLOW_READ) and request.method in ('GET', 'HEAD', 'OPTIONS'):
        return
    if is_waiting_child(user):
        raise PinWaiting()
