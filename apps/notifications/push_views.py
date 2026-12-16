"""Web push endpoints (push.py / webpush.py).

GET  /api/v1/push/key/          the VAPID public key (applicationServerKey)
POST /api/v1/push/subscribe/    a PushSubscription.toJSON() body: {endpoint, keys: {p256dh, auth}}
POST /api/v1/push/unsubscribe/  {endpoint}
POST /api/v1/push/test/         send a test push to my devices
"""
from django.utils.translation import gettext as _
from rest_framework import permissions, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from . import push, webpush
from .models import PushSubscription

ERRORS = {
    'push_endpoint_not_allowed': 'This browser push service is not supported.',
    'push_bad_keys': 'The browser sent an invalid subscription.',
}


@api_view(['GET'])
@permission_classes([permissions.IsAuthenticated])
def push_key(request):
    return Response({'public_key': webpush.public_key_b64(),
                     'devices': PushSubscription.objects.filter(user=request.user, is_active=True).count()})


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
def push_subscribe(request):
    try:
        push.subscribe(request.user, request.data, user_agent=request.META.get('HTTP_USER_AGENT', ''))
    except push.PushError as exc:
        return Response({'detail': _(ERRORS.get(exc.code, exc.code)), 'error_type': exc.code, 'status_code': 400,
                         'errors': {}}, status=400)
    return Response({'ok': True}, status=status.HTTP_201_CREATED)


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
def push_unsubscribe(request):
    return Response({'removed': push.unsubscribe(request.user, request.data.get('endpoint'))})


@api_view(['POST'])
@permission_classes([permissions.IsAuthenticated])
def push_test(request):
    sent = 0
    for sub in PushSubscription.objects.filter(user=request.user, is_active=True)[:push.MAX_DEVICES]:
        ok, _code = webpush.send(sub, {'title': 'PassMark Online', 'body': _('Notifications are on for this device.'),
                                       'url': '/notifications/', 'tag': 'pm-test'})
        sent += ok
    return Response({'sent': sent})
