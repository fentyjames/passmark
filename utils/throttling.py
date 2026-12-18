"""Scoped DRF throttles that tolerate a missing rate.

A scope with no entry in ``DEFAULT_THROTTLE_RATES`` (dev and tests empty that
dict) means "no throttling" instead of ``ImproperlyConfigured``. Production
rates live in ``config/settings/base.py``.
"""
from rest_framework.throttling import AnonRateThrottle, SimpleRateThrottle


class _Tolerant:
    def get_rate(self):
        try:
            return self.THROTTLE_RATES[self.scope]
        except KeyError:
            return None


class _UserOrIPThrottle(_Tolerant, SimpleRateThrottle):
    """Keyed by the signed-in user, else by client IP."""

    def get_cache_key(self, request, view):
        user = getattr(request, 'user', None)
        ident = f'u{user.pk}' if getattr(user, 'is_authenticated', False) else self.get_ident(request)
        return self.cache_format % {'scope': self.scope, 'ident': ident}


class RegisterThrottle(_Tolerant, AnonRateThrottle):
    """Public sign-up, per IP: caps scripted account creation."""
    scope = 'register'


class CheckoutThrottle(_UserOrIPThrottle):
    """Checkout start and promo quotes: each may call a payment gateway or
    probe promo codes, so cap them per account."""
    scope = 'checkout'


class PaperViewThrottle(_UserOrIPThrottle):
    """Original-paper page images (apps/exambank paper-view): each renders a
    PDF page server-side, so cap them per account."""
    scope = 'paper_view'


class PaperViewPageThrottle(_UserOrIPThrottle):
    """Page images of a paper the viewer opened: a 30-page paper loads 30 of
    them at once, so its own (larger) bucket keeps paging from 429s."""
    scope = 'paper_view_page'


class FullExamStartThrottle(_UserOrIPThrottle):
    """Starting a full exam (apps/exambank full_exam_views): each start may
    spend a grant use, so cap it per account like code redemption."""
    scope = 'exam_full_start'


class WrittenPhotoThrottle(_UserOrIPThrottle):
    """Photos of drawn answers in a written sitting (apps/exambank
    full_exam_views): each one is a scanned file write."""
    scope = 'exam_written_photo'


class MarkingThrottle(_UserOrIPThrottle):
    """Teachers' and reviewers' mark confirmations (apps/exambank
    full_exam_views): each one writes an audit-chain row."""
    scope = 'exam_marking'


class HealthThrottle(_Tolerant, AnonRateThrottle):
    """Public health check (apps/core/health.py), per IP. If the cache itself
    is down the request is let through, so the check can report that."""
    scope = 'health'

    def allow_request(self, request, view):
        try:
            return super().allow_request(request, view)
        except Exception:  # noqa: BLE001 — throttle store unavailable
            return True
