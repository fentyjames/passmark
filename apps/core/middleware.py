"""Turns UploadRejected into a 400/503 response outside DRF (spec §5.1).

process_view pre-parses multipart POSTs for views that aren't csrf_exempt.
Otherwise CsrfViewMiddleware.process_view would be first to read
request.POST, and a rejection raised there skips every process_exception
and becomes a 500. DRF views are csrf_exempt: they parse inside the view
(after JWT authentication) and format the error themselves."""
import re

from django.http import HttpResponse, JsonResponse
from django.utils.translation import gettext as _

from .upload_handlers import UploadRejected


def rejection_response(request, exc):
    body = {'detail': str(exc.detail), 'status_code': exc.status_code, 'error_type': exc.error_type}
    if request.path.startswith('/api/'):
        return JsonResponse(body, status=exc.status_code)
    return HttpResponse(str(exc.detail), status=exc.status_code,
                        content_type='text/plain; charset=utf-8')


class RequestBodyLimitMiddleware:
    """413 for an oversized non-file request body, before anything parses it.

    DATA_UPLOAD_MAX_MEMORY_SIZE (50 MB) is sized for the exam-bank question
    imports. Everywhere else a JSON / form body has no business being that
    big, so it is held to REQUEST_BODY_MAX_BYTES (5 MB). Multipart uploads are
    left to their per-feature file limits (the file parts are streamed to disk,
    not parsed into memory). Judged on Content-Length, so nothing is read."""

    def __init__(self, get_response):
        from django.conf import settings
        self.get_response = get_response
        self.default_max = int(getattr(settings, 'REQUEST_BODY_MAX_BYTES', 5 * 1024 * 1024))
        self.large_max = int(getattr(settings, 'DATA_UPLOAD_MAX_MEMORY_SIZE', None) or 0)
        self.large_paths = tuple(getattr(settings, 'REQUEST_BODY_LARGE_PATHS', ()))

    def limit_for(self, path):
        if self.large_max and path.startswith(self.large_paths):
            return max(self.large_max, self.default_max)
        return self.default_max

    def __call__(self, request):
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE') \
                and not (request.META.get('CONTENT_TYPE') or '').lower().startswith('multipart/'):
            try:
                length = int(request.META.get('CONTENT_LENGTH') or 0)
            except (TypeError, ValueError):
                length = 0
            limit = self.limit_for(request.path)
            if length > limit:
                mb = max(1, limit // (1024 * 1024))
                detail = _('The request is too large (limit %(mb)d MB).') % {'mb': mb}
                if request.path.startswith('/api/'):
                    return JsonResponse({'detail': detail, 'status_code': 413,
                                         'error_type': 'request_too_large', 'errors': {}}, status=413)
                return HttpResponse(detail, status=413, content_type='text/plain; charset=utf-8')
        return self.get_response(request)


class UploadRejectedMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method != 'POST' or getattr(view_func, 'csrf_exempt', False):
            return None
        if not (request.content_type or '').startswith('multipart/'):
            return None
        try:
            request.FILES   # forces the multipart parse through the scanning handlers
        except UploadRejected as exc:
            return rejection_response(request, exc)
        return None

    def process_exception(self, request, exception):
        if isinstance(exception, UploadRejected):
            return rejection_response(request, exception)
        return None


# Every request that makes the local model do work. Reads (chat history,
# documents, the model list) keep working while the AI tutor is off.
# Every endpoint that runs the language model. The teacher AI Lesson Studio
# lives under /api/v1/curriculum/ai-companion/ (lesson plans, question generation).
_AI_WORK = re.compile(
    r'^/api/v1/exam-bank/ai-generate/'
    r'|^/api/v1/exam-bank/questions/[^/]+/suggest-answer/$'
    r'|^/api/v1/exam-bank/questions/ai-answers/$'
)


class AITutorSwitchMiddleware:
    """Refuses AI work with 503 {error_type: 'ai_disabled'} while a super admin
    has turned the AI tutor off (Security settings). Auth.apiFetch in
    base.html turns that into a "the AI tutor is turned off" dialog."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method == 'POST' and _AI_WORK.match(request.path):
            from . import runtime_config
            if not runtime_config.ai_enabled():
                response = JsonResponse({
                    'detail': _('The AI tutor has been turned off by the administrator.'),
                    'status_code': 503, 'error_type': 'ai_disabled'}, status=503)
                response['X-AI-Disabled'] = '1'
                return response
        return self.get_response(request)


# Browser features the app never uses. Camera, microphone, fullscreen,
# display-capture and clipboard stay at the browser default (self, and
# delegable to the Jitsi iframe), so they are deliberately not listed.
PERMISSIONS_POLICY = ', '.join(f'{name}=()' for name in (
    'geolocation', 'payment', 'usb', 'serial', 'bluetooth', 'hid', 'midi',
    'magnetometer', 'gyroscope', 'accelerometer', 'ambient-light-sensor',
    'browsing-topics', 'interest-cohort',
))

# Directives that hold without touching scripts or styles: no plugins, no
# <base> hijack, no framing by other sites, forms post only to this server.
# A script-src policy needs the inline scripts and Alpine's eval removed first.
CONTENT_SECURITY_POLICY = "object-src 'none'; base-uri 'self'; frame-ancestors 'self'; form-action 'self'"


# Pages with a Google/Apple button. Their sign-in window reports back through
# window.opener, which Django's default "same-origin" opener policy cuts off.
SOCIAL_POPUP_PATHS = frozenset(('/login/', '/accounts/login/', '/register/', '/profile/'))


class SecurityHeadersMiddleware:
    """Permissions-Policy and a baseline Content-Security-Policy (audit F-14).

    Responses that already carry a CSP (the sandboxed media responses in
    config/ranged_media.py) keep their own.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        response.headers.setdefault('Permissions-Policy', PERMISSIONS_POLICY)
        response.headers.setdefault('Content-Security-Policy', CONTENT_SECURITY_POLICY)
        if request.path in SOCIAL_POPUP_PATHS:
            # SecurityMiddleware runs after this and keeps a value already set.
            response.headers.setdefault('Cross-Origin-Opener-Policy', 'same-origin-allow-popups')
            # Google checks the page's address; the default "same-origin" hides it.
            # Other sites see only https://host, never the path or query.
            response.headers.setdefault('Referrer-Policy', 'strict-origin-when-cross-origin')
        return response
