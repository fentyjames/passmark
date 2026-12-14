"""
JWT authentication middleware for Django Channels (WebSocket).

The SPA authenticates with JWT access tokens stored in localStorage (no Django
session cookie), so the default session-based AuthMiddlewareStack resolves
WebSocket connections to AnonymousUser. This middleware reads an access token
from the `?token=` query string and resolves scope['user'] from it.
"""
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.contrib.auth.models import AnonymousUser

from .pin_gate import is_waiting_child


def resolve_token(token):
    """(user, sid) for a valid access token whose session is still active,
    else (AnonymousUser(), None). Sync so tests can call it directly."""
    from django.contrib.auth import get_user_model
    from rest_framework_simplejwt.exceptions import TokenError
    from rest_framework_simplejwt.tokens import AccessToken

    from . import sessions

    User = get_user_model()
    try:
        access = AccessToken(token)
        sid = access.get(sessions.SID_CLAIM)
        if sid is not None and not sessions.is_active(sid):
            return AnonymousUser(), None
        user = User.objects.get(id=access['user_id'])
        if is_waiting_child(user):
            return AnonymousUser(), None
        return user, (str(sid) if sid is not None else None)
    except (TokenError, KeyError, User.DoesNotExist):
        return AnonymousUser(), None


def session_user_refused(scope):
    """A session-cookie user (AuthMiddlewareStack) whose Django session belongs to
    an ended LoginSession, or who is a waiting PIN child, connects anonymously."""
    from . import sessions
    user = scope.get('user')
    if not getattr(user, 'is_authenticated', False):
        return False
    return sessions.django_session_ended(scope.get('session')) or is_waiting_child(user)


_resolve = database_sync_to_async(resolve_token)
_session_refused = database_sync_to_async(session_user_refused)


class JWTAuthMiddleware(BaseMiddleware):
    """Populate scope['user'] (and scope['login_session_id']) from a JWT
    access token in the query string."""

    async def __call__(self, scope, receive, send):
        query = parse_qs(scope.get('query_string', b'').decode())
        token = query.get('token', [None])[0]
        if token:
            scope['user'], scope['login_session_id'] = await _resolve(token)
        elif await _session_refused(scope):
            # A session-cookie user (AuthMiddlewareStack) is gated the same way.
            scope['user'] = AnonymousUser()
        return await super().__call__(scope, receive, send)
