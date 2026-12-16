"""E38B — بث الجلسة الحية بصلاحيات.

قبل التعديل ده: أي حد (حتى anonymous) كان بيدخل ws/live/<id>/ ويبعت أي JSON
ويتوزّع على كل المشاهدين. دلوقتي: تسجيل دخول + نفس شرط watch_live، ومفيش
relay لأي شكل رسالة مش معروف.
"""
import json

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer

CLOSE_UNAUTHENTICATED = 4401
CLOSE_FORBIDDEN = 4403

# الأشكال المسموحة من العميل — أي حاجة تانية بتترفض
ALLOWED_CLIENT_TYPES = frozenset({'ping', 'chat', 'signal'})


class LiveStreamConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.session_id = self.scope['url_route']['kwargs']['session_id']
        self.group_name = 'live_%s' % self.session_id
        user = self.scope.get('user')

        access = await self._access(user)
        if access is None:
            await self.close(code=CLOSE_FORBIDDEN)
            return
        if not access.allowed:
            code = CLOSE_UNAUTHENTICATED if access.reason == 'authentication_required' else CLOSE_FORBIDDEN
            await self.close(code=code)
            return

        self.is_host = access.is_host
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        await self.send(text_data=json.dumps({'type': 'ready', 'is_host': self.is_host}))

    async def disconnect(self, close_code):
        if getattr(self, 'group_name', None):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        try:
            payload = json.loads(text_data or '{}')
        except (TypeError, ValueError):
            await self.send(text_data=json.dumps({'type': 'error', 'code': 'bad_json'}))
            return

        kind = payload.get('type')
        if kind not in ALLOWED_CLIENT_TYPES:
            await self.send(text_data=json.dumps({'type': 'error', 'code': 'unsupported_type'}))
            return
        if kind == 'ping':
            await self.send(text_data=json.dumps({'type': 'pong'}))
            return
        if kind == 'chat' and not getattr(self, 'is_host', False):
            # الشات في البث المباشر للمضيف بس
            await self.send(text_data=json.dumps({'type': 'error', 'code': 'host_only'}))
            return

        await self.channel_layer.group_send(
            self.group_name,
            {'type': 'stream_message', 'message': {'type': kind, 'payload': payload.get('payload')}},
        )

    async def stream_message(self, event):
        await self.send(text_data=json.dumps(event['message']))

    @database_sync_to_async
    def _access(self, user):
        from workshops.live_access import can_join_live_session
        from workshops.models import LiveSession

        session = (
            LiveSession.objects.select_related('group', 'instructor')
            .filter(pk=self.session_id, is_active=True)
            .first()
        )
        if session is None:
            return None
        return can_join_live_session(user, session)
