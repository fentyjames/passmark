"""Session & device admin API — /api/v1/session-admin/.

Thin HTTP layer over apps/accounts/session_admin.py (capabilities, scope,
filters, masking, row shape) and apps/accounts/sessions.py (ending sessions).
Out-of-scope or malformed ids are 404. Exports use ?file=csv|xlsx.
"""
import uuid

from django.db import transaction
from django.http import Http404
from rest_framework import permissions, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from . import session_admin as sa
from . import session_reports as reports
from . import sessions, user_admin
from .audit_chain import record_admin_action
from .models import Device, LoginSession
from .permissions import IsActiveUser
from .user_admin_views import _export, _file_kind

RECENT = 20


class HasSessionAdminAccess(permissions.BasePermission):
    def has_permission(self, request, view):
        return sa.CAP_VIEW in sa.capabilities(request.user)


_AUDIT_FILTER_KEYS = ('q', 'organization', 'ip', 'device_type', 'browser', 'os', 'country', 'city',
                      'from', 'to', 'status', 'new_device', 'success', 'reason', 'kind', 'file',
                      'page_size')


def _audit_filters(params):
    return {k: [str(v)[:200] for v in params.getlist(k)[:5]]
            for k in _AUDIT_FILTER_KEYS if k in params}


class _SessionAdminBase(viewsets.GenericViewSet):
    permission_classes = [IsActiveUser, HasSessionAdminAccess]

    @property
    def caps(self):
        if not hasattr(self, '_caps'):
            self._caps = sa.capabilities(self.request.user)
        return self._caps

    @property
    def sensitive(self):
        return sa.CAP_VIEW_SENSITIVE in self.caps

    @staticmethod
    def _get_scoped(qs, pk):
        try:
            uuid.UUID(str(pk))
        except ValueError:
            raise Http404
        obj = qs.filter(pk=pk).first()
        if obj is None:
            raise Http404
        return obj

    def _export_response(self, qs, *, header, row_fn, action_name, resource, stem, title):
        sa.require(self.request.user, sa.CAP_EXPORT)
        qs = qs[:sa.EXPORT_MAX]
        kind = _file_kind(self.request)
        record_admin_action(self.request.user, action_name, resource, request=self.request,
                            extra={'filters': _audit_filters(self.request.query_params), 'count': qs.count(),
                                   'file': kind, 'sensitive': self.sensitive})
        rows = (row_fn(obj, self.caps) for obj in qs.iterator(chunk_size=500))
        return _export(stem, header, rows, kind, title, request=self.request)


class SessionAdminMetaViewSet(_SessionAdminBase):
    @action(detail=False, methods=['get'])
    def me(self, request):
        u = request.user
        platform = user_admin.is_superadmin(u) or not u.organization_id
        return Response({
            'capabilities': sorted(self.caps),
            'scope': 'platform' if platform else 'organization',
            'organization': ({'id': str(u.organization_id), 'name': u.organization.name}
                             if u.organization_id else None),
        })

    @action(detail=False, methods=['get'])
    def stats(self, request):
        susp = reports.suspicious_count_24h(request.user)
        return Response({**sa.stats(request.user), 'suspicious_24h': susp})


class SessionAdminSessionViewSet(_SessionAdminBase):
    def _qs(self):
        return sa.filter_sessions(sa.scoped_sessions(self.request.user), self.request.query_params,
                                  sensitive=self.sensitive)

    def list(self, request):
        page = self.paginate_queryset(self._qs())
        return self.get_paginated_response([sa.session_row(s, request.user, self.caps) for s in page])

    def retrieve(self, request, pk=None):
        s = self._get_scoped(sa.scoped_sessions(request.user), pk)
        return Response(sa.session_row(s, request.user, self.caps))

    @action(detail=False, methods=['get'])
    def export(self, request):
        return self._export_response(self._qs(), header=sa.SESSION_HEADER, row_fn=sa.session_export_row,
                            action_name='SESSION_EXPORT', resource='login_session',
                            stem='login_sessions', title='Sessions')

    @action(detail=True, methods=['post'])
    def revoke(self, request, pk=None):
        s = self._get_scoped(sa.scoped_sessions(request.user), pk)
        sa.check_can_act(request.user, s.user)
        note = sa.clean_reason(request.data)
        if not sessions.revoke(request.user, s, reason=LoginSession.REASON_ADMIN, note=note,
                               request=request):
            raise user_admin.AdminActionConflict({'detail': 'This session has already ended.'})
        s = sa.scoped_sessions(request.user).get(pk=s.pk)
        return Response(sa.session_row(s, request.user, self.caps))


class SessionAdminDeviceViewSet(_SessionAdminBase):
    def _qs(self):
        return sa.filter_devices(sa.scoped_devices(self.request.user), self.request.query_params)

    def list(self, request):
        page = self.paginate_queryset(self._qs())
        return self.get_paginated_response([sa.device_row(d, request.user, self.caps) for d in page])

    def retrieve(self, request, pk=None):
        d = self._get_scoped(sa.scoped_devices(request.user), pk)
        row = sa.device_row(d, request.user, self.caps)
        recent = sa.scoped_sessions(request.user).filter(device=d).order_by('-created_at')[:RECENT]
        row['sessions'] = [sa.session_row(s, request.user, self.caps) for s in recent]
        return Response(row)

    @action(detail=False, methods=['get'])
    def export(self, request):
        return self._export_response(self._qs(), header=sa.DEVICE_HEADER, row_fn=sa.device_export_row,
                            action_name='DEVICE_EXPORT', resource='device',
                            stem='devices', title='Devices')

    @action(detail=True, methods=['post'])
    def deactivate(self, request, pk=None):
        d = self._get_scoped(sa.scoped_devices(request.user), pk)
        sa.check_can_act(request.user, d.user)
        note = sa.clean_reason(request.data)
        with transaction.atomic():  # one deactivation per device, even on double-click
            locked = Device.objects.select_for_update().get(pk=d.pk)
            if locked.deactivated_at is not None:
                raise user_admin.AdminActionConflict({'detail': 'This device is already deactivated.'})
            revoked = sessions.deactivate_device(request.user, locked, note=note, request=request)
        row = sa.device_row(sa.scoped_devices(request.user).get(pk=d.pk), request.user, self.caps)
        row['sessions_revoked'] = revoked
        return Response(row)


class SessionAdminAttemptViewSet(_SessionAdminBase):
    def _qs(self):
        return sa.filter_attempts(sa.scoped_attempts(self.request.user), self.request.query_params,
                                  sensitive=self.sensitive)

    def list(self, request):
        page = self.paginate_queryset(self._qs())
        return self.get_paginated_response([sa.attempt_row(a, self.caps) for a in page])

    @action(detail=False, methods=['get'])
    def export(self, request):
        return self._export_response(self._qs(), header=sa.ATTEMPT_HEADER, row_fn=sa.attempt_export_row,
                            action_name='LOGIN_ATTEMPT_EXPORT', resource='login_attempt',
                            stem='login_attempts', title='Login attempts')


class SessionAdminUserViewSet(_SessionAdminBase):
    def _target(self, pk):
        return self._get_scoped(user_admin.scoped_users(self.request.user), pk)

    @action(detail=True, methods=['get'])
    def sessions(self, request, pk=None):
        target = self._target(pk)
        recent = sa.scoped_sessions(request.user).filter(user=target).order_by('-created_at')[:RECENT]
        devices = sa.scoped_devices(request.user).filter(user=target).order_by('-updated_at')
        return Response({
            'user': sa.user_ref(target),
            'actions': {'revoke_all': sa.can_act_on(request.user, target, self.caps)},
            'sessions': [sa.session_row(s, request.user, self.caps) for s in recent],
            'devices': [sa.device_row(d, request.user, self.caps) for d in devices],
        })

    @action(detail=True, methods=['post'], url_path='revoke-all')
    def revoke_all(self, request, pk=None):
        target = self._target(pk)
        sa.check_can_act(request.user, target)
        note = sa.clean_reason(request.data)
        n = sessions.revoke_all_for_user(request.user, target, reason=LoginSession.REASON_ADMIN_ALL,
                                         note=note, request=request)
        return Response({'sessions_revoked': n})


class SessionAdminReportViewSet(_SessionAdminBase):
    lookup_field = 'kind'
    lookup_value_regex = '[a-z-]+'

    def _build(self, kind):
        try:
            return reports.build(kind, self.request.user, self.request.query_params)
        except reports.UnknownReport:
            raise Http404

    def list(self, request):
        return Response({'kinds': list(reports.KINDS)})

    def retrieve(self, request, kind=None):
        rep = self._build(kind)
        page = self.paginate_queryset(rep.rows)
        resp = self.get_paginated_response([rep.row(obj) for obj in page])
        resp.data.update({
            'kind': rep.kind, 'summary': rep.summary,
            'window': {'from': rep.start.isoformat() if rep.start else None,
                       'to': rep.end.isoformat() if rep.end else None},
        })
        return resp

    @action(detail=True, methods=['get'])
    def export(self, request, kind=None):
        sa.require(request.user, sa.CAP_EXPORT)
        rep = self._build(kind)
        rows = rep.rows[:sa.EXPORT_MAX]
        count = len(rows) if isinstance(rows, list) else rows.count()
        file_kind = _file_kind(request)
        record_admin_action(request.user, 'SESSION_REPORT_EXPORT', 'session_report', kind,
                            request=request,
                            extra={'kind': kind, 'filters': _audit_filters(request.query_params),
                                   'count': count, 'file': file_kind, 'sensitive': self.sensitive})
        it = iter(rows) if isinstance(rows, list) else rows.iterator(chunk_size=500)
        return _export(f'session_report_{kind}', rep.header, (rep.export_row(o) for o in it),
                       file_kind, f'Session Report — {kind.replace("-", " ").title()}', request=request)
