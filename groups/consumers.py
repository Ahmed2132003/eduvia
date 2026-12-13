"""E38 — شات الجروب لحظي.

الفرق الجوهري عن workshops.consumers.LiveStreamConsumer: القرار هنا مبني على
نفس دالة الصلاحية اللي الـ view بيستخدمها، والمرفوض بيتقفل بكود العميل يقدر
يفهمه، ومفيش أي relay لأي JSON جاي من العميل — الرسائل بتتحفظ عن طريق HTTP
والـ view هو اللي بيبثها.
"""
import json

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

# أكواد الإغلاق اللي العميل بيفرّق بيها
CLOSE_UNAUTHENTICATED = 4401
CLOSE_FORBIDDEN = 4403


class GroupChatConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        user = self.scope.get('user')
        self.group_id = self.scope['url_route']['kwargs']['group_id']
        self.room = 'group_%s' % self.group_id

        access = await self._access(user)
        if access is None:
            await self.close(code=CLOSE_FORBIDDEN)
            return
        if not access.allowed:
            code = CLOSE_UNAUTHENTICATED if access.reason == 'authentication_required' else CLOSE_FORBIDDEN
            await self.close(code=code)
            return

        self.can_post = access.can_post
        await self.channel_layer.group_add(self.room, self.channel_name)
        await self.accept()
        await self.send_json({'type': 'ready', 'can_post': self.can_post})

    async def disconnect(self, code):
        if getattr(self, 'room', None):
            await self.channel_layer.group_discard(self.room, self.channel_name)

    async def receive_json(self, content, **kwargs):
        """مفيش relay. المسموح: ping، ورسالة من اللي مسموح له بالإرسال تتحول لـ HTTP.

        أي نوع تاني بيترفض برسالة واضحة، ومش بيتبث لحد.
        """
        kind = (content or {}).get('type')
        if kind == 'ping':
            await self.send_json({'type': 'pong'})
            return
        if kind == 'send_message':
            # الرسائل بتحفظ عن طريق HTTP عشان تمر على نفس تحقّق الـ view؛
            # السوكيت مش بيكتب في الداتابيز.
            await self.send_json({
                'type': 'error',
                'code': 'post_over_http',
                'can_post': bool(getattr(self, 'can_post', False)),
            })
            return
        await self.send_json({'type': 'error', 'code': 'unsupported_type'})

    # ── البث من الـ view ───────────────────────────────────────────────────
    async def chat_message(self, event):
        await self.send_json({
            'type': 'chat_message',
            'message_id': event.get('message_id'),
            'html': event.get('html', ''),
        })

    @database_sync_to_async
    def _access(self, user):
        from groups.chat_access import can_use_group_chat
        from groups.models import TeacherGroup

        group = TeacherGroup.objects.filter(pk=self.group_id).first()
        if group is None:
            return None
        return can_use_group_chat(user, group)
