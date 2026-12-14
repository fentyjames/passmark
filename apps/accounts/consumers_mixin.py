"""Close a WebSocket when its sign-in session is revoked.

sessions.revoke() sends {'type': 'session.revoked'} to group session.<sid>;
consumers that join that group close with 4401 (custom "session ended")."""
from . import sessions

SESSION_ENDED_CLOSE_CODE = 4401


class SessionBoundConsumerMixin:
    async def join_session_group(self):
        sid = self.scope.get('login_session_id')
        if sid:
            self._session_group = sessions.session_group(sid)
            await self.channel_layer.group_add(self._session_group, self.channel_name)

    async def leave_session_group(self):
        group = getattr(self, '_session_group', None)
        if group:
            await self.channel_layer.group_discard(group, self.channel_name)

    async def session_revoked(self, event):
        await self.close(code=SESSION_ENDED_CLOSE_CODE)
