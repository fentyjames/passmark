"""Self-service sign-in sessions — /api/v1/sessions/mine/ (spec §7, Slice D).

A user sees and ends only their own sessions. The current session is the one
the request's JWT belongs to (request.login_session_id).
"""
import uuid

from django.http import Http404
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from . import session_admin as sa
from . import sessions
from .models import LoginSession
from .permissions import IsActiveUser
from .user_admin import AdminActionConflict

RECENT = 20


class MySessionsViewSet(viewsets.GenericViewSet):
    permission_classes = [IsActiveUser]
    pagination_class = None
    queryset = LoginSession.objects.none()

    def _current(self):
        return getattr(self.request, 'login_session_id', None)

    def _own(self, pk):
        try:
            uuid.UUID(str(pk))
        except ValueError:
            raise Http404
        s = LoginSession.objects.filter(user=self.request.user, pk=pk).first()
        if s is None:
            raise Http404
        return s

    def _row(self, s, current):
        status = sa.effective_status(s)
        return {
            'id': str(s.id), 'browser': s.browser, 'os': s.os, 'device_type': s.device_type,
            'place': ', '.join(p for p in (s.geo_city, s.geo_country) if p),
            'ip': sa.mask_ip(s.ip_address, False),
            'created_at': s.created_at.isoformat(), 'last_activity_at': s.last_activity_at.isoformat(),
            'status': status, 'current': str(s.id) == current,
            'is_new_device': s.is_new_device, 'mfa_used': s.mfa_used,
        }

    def list(self, request):
        current = self._current()
        current = str(current) if current else None
        mine = LoginSession.objects.filter(user=request.user)
        live = list(mine.filter(status=LoginSession.STATUS_ACTIVE).order_by('-created_at'))
        rest = list(mine.exclude(status=LoginSession.STATUS_ACTIVE)
                    .order_by('-created_at')[:max(RECENT - len(live), 0)])
        rows = [self._row(s, current) for s in live + rest]
        rows.sort(key=lambda r: (r['status'] != LoginSession.STATUS_ACTIVE, not r['current']))
        return Response({'current': current, 'results': rows})

    @action(detail=True, methods=['post'])
    def end(self, request, pk=None):
        s = self._own(pk)
        if sa.effective_status(s) != LoginSession.STATUS_ACTIVE:
            raise AdminActionConflict({'detail': 'This session has already ended.'})
        current = self._current()
        here = str(s.id) == (str(current) if current else None)
        if here:
            done = sessions.logout(s.id)
        else:
            done = sessions.revoke(request.user, s, reason=LoginSession.REASON_OTHER_DEVICES,
                                   request=request, audit=True)
        if not done:
            raise AdminActionConflict({'detail': 'This session has already ended.'})
        return Response({'ended': True, 'signed_out_here': here})

    @action(detail=False, methods=['post'], url_path='end-others')
    def end_others(self, request):
        current = self._current()
        if not current:
            raise ValidationError({'detail': 'Sign in again on this device to use this.'})
        n = sessions.revoke_all_for_user(request.user, request.user,
                                         reason=LoginSession.REASON_OTHER_DEVICES,
                                         keep_sid=current, request=request, audit=True)
        return Response({'sessions_ended': n})
