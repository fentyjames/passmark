"""
Custom Middleware for PassMark Online
AuditLogMiddleware | OfflineContextMiddleware | RateLimitMiddleware
"""
import json
import time
import uuid
from urllib.parse import urlencode

from django.utils.deprecation import MiddlewareMixin
from django.utils import timezone
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from rest_framework import status

from . import mfa as mfa_service
from .models import AuditLog
from .net import client_ip


class AuditLogMiddleware(MiddlewareMixin):
    """
    Logs every API request with:
    - User identity
    - IP address
    - Endpoint and method
    - Response status and time
    - User agent
    """

    SENSITIVE_MFA_PATHS = ('/mfa/setup/', '/mfa/activate/', '/mfa/verify/',
                           '/mfa/disable/', '/mfa/recovery-codes/regenerate/')

    # JSON keys whose values must never reach the audit table (login,
    # register, change/reset password, refresh/reset tokens).
    SENSITIVE_KEY_PARTS = ('password', 'token', 'secret', 'otp', 'code',
                           'refresh', 'access', 'pin')

    def _redact(self, value):
        if isinstance(value, dict):
            return {k: ('[redacted]' if any(p in str(k).lower() for p in self.SENSITIVE_KEY_PARTS)
                        else self._redact(v)) for k, v in value.items()}
        if isinstance(value, list):
            return [self._redact(v) for v in value]
        return value

    def _body_preview_for(self, path, body):
        if any(s in path for s in self.SENSITIVE_MFA_PATHS):
            return '[redacted: MFA secret material]'
        try:
            text = body.decode('utf-8')
        except Exception:
            return ''
        if not text:
            return ''
        try:
            parsed = json.loads(text)
        except ValueError:
            # Unparseable: never store raw text that could hold a credential.
            return '[redacted: unparseable body]' if any(
                p in text.lower() for p in self.SENSITIVE_KEY_PARTS) else text[:500]
        return json.dumps(self._redact(parsed), ensure_ascii=False)[:500]

    def process_request(self, request):
        request._start_time = time.time()
        return None

    def process_response(self, request, response):
        if not hasattr(request, '_start_time'):
            return response

        # Skip static/media/admin requests
        path = request.path
        if any(p in path for p in ['/static/', '/media/', '/admin/', '/__debug__/']):
            return response

        response_time = int((time.time() - request._start_time) * 1000)

        # Determine action
        action_map = {
            'GET': 'READ',
            'POST': 'CREATE',
            'PUT': 'UPDATE',
            'PATCH': 'UPDATE',
            'DELETE': 'DELETE',
        }
        action = action_map.get(request.method, 'OTHER')

        # Extract resource type from path
        parts = [p for p in path.split('/') if p and p not in ['api', 'v1']]
        resource_type = parts[0] if parts else 'unknown'
        resource_id = parts[1] if len(parts) > 1 else ''

        # Get user
        user = request.user if request.user.is_authenticated else None

        # Get IP
        ip = client_ip(request)

        # Get request data (safely)
        body_preview = ''
        if request.method in ['POST', 'PUT', 'PATCH']:
            try:
                raw = request.body if request.content_type == 'application/json' else b''
            except Exception:
                raw = b''
            body_preview = self._body_preview_for(path, raw)

        # Create audit log asynchronously (using Celery in production)
        try:
            AuditLog.objects.create(
                user=user,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id if len(str(resource_id)) < 255 else '',
                method=request.method,
                path=path[:500],
                ip_address=ip,
                user_agent=request.META.get('HTTP_USER_AGENT', '')[:500],
                status_code=response.status_code,
                response_time_ms=response_time,
                request_data={'body_preview': body_preview},
            )
        except:
            pass

        return response


class OfflineContextMiddleware(MiddlewareMixin):
    """
    Detects offline mode from headers:
    - X-Offline-Mode: true
    - X-Device-ID: device-uuid
    - X-Sync-Token: last-sync-token

    Sets context for row-level security and sync handling.
    """

    def process_request(self, request):
        request.offline_mode = request.META.get('HTTP_X_OFFLINE_MODE', '').lower() == 'true'
        request.device_id = request.META.get('HTTP_X_DEVICE_ID', '')
        request.sync_token = request.META.get('HTTP_X_SYNC_TOKEN', '')

        if request.offline_mode and request.user.is_authenticated:
            # Update user's device sync info
            from .models import Device
            Device.objects.update_or_create(
                user=request.user,
                device_id=request.device_id or 'unknown',
                defaults={
                    'last_sync_at': timezone.now(),
                    'sync_token': request.sync_token or str(uuid.uuid4()),
                    'ip_address': self.get_client_ip(request),
                }
            )

        return None

    def get_client_ip(self, request):
        return client_ip(request)


class AdminMFAMiddleware(MiddlewareMixin):
    """Force an MFA challenge for staff with MFA enabled before /admin/ access."""

    EXEMPT = ('/admin/mfa-challenge/', '/admin/login/', '/admin/logout/', '/admin/jsi18n/')

    def process_request(self, request):
        path = request.path
        if not path.startswith('/admin/'):
            return None
        if any(path == e or path.startswith(e) for e in self.EXEMPT):
            return None
        user = getattr(request, 'user', None)
        if not (user and user.is_authenticated and user.is_staff):
            return None
        mfa = getattr(user, 'mfa', None)
        if not (mfa and mfa.is_enabled):
            return None
        if mfa_service.session_mfa_is_fresh(request):
            return None
        return redirect(reverse('admin-mfa-challenge') + '?' + urlencode({'next': path}))


class RateLimitMiddleware(MiddlewareMixin):
    """
    Rate limits per user role:
    - Students: 200 requests/minute
    - Teachers: 500 requests/minute
    - Admins: 1000 requests/minute
    - Offline sync: Exempt from rate limiting
    """

    RATE_LIMITS = {
        'guest': 100,
        'student': 200,
        'parent': 200,
        'auditor': 500,
        'teacher': 500,
        'admin': 1000,
        'superadmin': 2000,
    }

    def process_request(self, request):
        # Skip rate limiting for certain paths
        if any(p in request.path for p in ['/static/', '/media/', '/admin/', '/api/schema/', '/api/docs/']):
            return None

        # Skip if offline sync
        if request.META.get('HTTP_X_OFFLINE_MODE', '').lower() == 'true':
            return None

        # Get identifier
        if request.user.is_authenticated:
            identifier = f"rate_limit:{request.user.id}"
            role = request.user.role
        else:
            identifier = f"rate_limit:{self.get_client_ip(request)}"
            role = 'guest'

        limit = self.RATE_LIMITS.get(role, 200)

        # Check cache
        current = cache.get(identifier, 0)
        if current >= limit:
            return JsonResponse(
                {"detail": "Rate limit exceeded. Please try again later."},
                status=status.HTTP_429_TOO_MANY_REQUESTS
            )

        # Increment counter (1-minute window)
        cache.set(identifier, current + 1, 60)
        return None

    def get_client_ip(self, request):
        return client_ip(request)


class JWTCookieAuthenticationMiddleware(MiddlewareMixin):
    """
    Bridges JWT access tokens stored in cookies/headers to Django's standard request.user
    and session. Ensures seamless SSR page navigation when users authenticate via SPA/API.

    Both directions honour the LoginSession (apps.accounts.sessions): a Django session
    bound to a LoginSession that has ended is flushed, and a token whose `sid` is no
    longer active never logs the browser in (its stale `al_access` cookie is cleared).
    """
    def process_request(self, request):
        from apps.accounts import sessions
        user = getattr(request, 'user', None)
        if user and user.is_authenticated:
            if not sessions.django_session_ended(getattr(request, 'session', None)):
                return None
            from django.contrib.auth import logout as django_logout
            django_logout(request)  # flushes the session, request.user -> AnonymousUser

        # Check for access token in cookie or authorization header
        token = request.COOKIES.get('al_access')
        from_cookie = bool(token)
        if not token:
            auth_header = request.META.get('HTTP_AUTHORIZATION', '')
            if auth_header.startswith('Bearer '):
                token = auth_header.split(' ', 1)[1].strip()

        if token:
            try:
                from rest_framework_simplejwt.tokens import AccessToken
                from apps.accounts.models import User
                validated = AccessToken(token)
                sid = validated.get(sessions.SID_CLAIM)
                if sid is not None and not sessions.is_active(sid):
                    request._al_clear_access_cookie = from_cookie
                    return None
                user_id = validated.get('user_id')
                if user_id:
                    matched_user = User.objects.filter(id=user_id, is_active=True).first()
                    if matched_user:
                        request.user = matched_user
                        if hasattr(request, 'session') and not request.session.get('_auth_user_id'):
                            sessions.bind_django_session(
                                request, matched_user, sid,
                                browser_session=sessions.is_browser_session(validated))
            except Exception:
                pass
        return None

    def process_response(self, request, response):
        # A sign-in view that just set a fresh al_access keeps it.
        if getattr(request, '_al_clear_access_cookie', False) and 'al_access' not in response.cookies:
            from apps.accounts.auth_cookies import clear_auth_cookies
            clear_auth_cookies(response)
        return response


class PinWaitingPageMiddleware(MiddlewareMixin):
    """Send a PIN child who has not been accepted into a class to the waiting page
    instead of any app page (the API and WebSockets are gated separately)."""

    def process_request(self, request):
        from django.shortcuts import redirect
        from apps.accounts import pin_gate
        if request.method not in ('GET', 'HEAD'):
            return None
        path = request.path
        if path.startswith('/api/') or path.startswith(pin_gate.PAGE_ALLOW):
            return None
        user = getattr(request, 'user', None)
        if user is not None and pin_gate.is_waiting_child(user):
            return redirect(pin_gate.WAITING_PAGE)
        return None
