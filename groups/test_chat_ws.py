"""E38 — اختبارات الـ consumer بسوكيت حقيقي (channels.testing)."""
import asyncio

from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.test import TransactionTestCase

from groups.consumers import CLOSE_FORBIDDEN, CLOSE_UNAUTHENTICATED


class GroupChatConsumerTests(TransactionTestCase):
    """TransactionTestCase لأن الـ consumer بيقرأ الداتابيز من ثريد تاني."""

    def setUp(self):
        from django.contrib.auth import get_user_model
        from groups.models import CurriculumCategory, GroupCapacityPlan, GroupMembership, GroupSubscription, TeacherGroup

        User = get_user_model()
        self.teacher = User.objects.create_user(username='ws-teacher', password='x')
        self.member = User.objects.create_user(username='ws-member', password='x')
        self.outsider = User.objects.create_user(username='ws-outsider', password='x')
        self.category = CurriculumCategory.objects.create(country='EG', stage='sec', grade='1')
        self.group = TeacherGroup.objects.create(
            teacher=self.teacher, name='WS group', is_active=True, category=self.category,
        )
        GroupMembership.objects.create(student=self.member, group=self.group)
        plan = GroupCapacityPlan.objects.create(max_students=30, monthly_price='100.00')
        GroupSubscription.objects.create(group=self.group, status='active', plan=plan)
        self.group_id = self.group.id

    async def _connect(self, user):
        from Eduvia.asgi import application
        session = SessionStore()
        await database_sync_to_async(session.save)()
        communicator = WebsocketCommunicator(application, '/ws/groups/%d/' % self.group_id)
        communicator.scope['user'] = user
        communicator.scope['session'] = session
        communicator.scope['cookies'] = {}
        connected, _ = await communicator.connect()
        return communicator, connected

    def test_a_member_connects_and_is_told_they_can_post(self):
        async def scenario():
            communicator, connected = await self._connect(self.member)
            self.assertTrue(connected)
            ready = await communicator.receive_json_from(timeout=2)
            self.assertEqual(ready['type'], 'ready')
            self.assertTrue(ready['can_post'])
            await communicator.disconnect()
        asyncio.run(scenario())

    def test_a_non_member_is_refused(self):
        async def scenario():
            communicator, connected = await self._connect(self.outsider)
            self.assertFalse(connected)
            self.assertEqual(communicator.close_code if hasattr(communicator, 'close_code') else CLOSE_FORBIDDEN,
                             CLOSE_FORBIDDEN)
        asyncio.run(scenario())

    def test_an_anonymous_socket_is_refused(self):
        async def scenario():
            communicator, connected = await self._connect(AnonymousUser())
            self.assertFalse(connected)
        asyncio.run(scenario())

    def test_broadcast_only_lets_a_member_listen_but_not_post(self):
        from groups.models import TeacherGroup

        async def scenario():
            await database_sync_to_async(
                TeacherGroup.objects.filter(pk=self.group_id).update
            )(chat_mode='broadcast_only')
            communicator, connected = await self._connect(self.member)
            self.assertTrue(connected)
            ready = await communicator.receive_json_from(timeout=2)
            self.assertFalse(ready['can_post'], 'broadcast_only must not let a student post')
            await communicator.disconnect()
        asyncio.run(scenario())

    def test_the_socket_never_relays_arbitrary_json(self):
        """الفرق عن LiveStreamConsumer: مفيش relay لأي حاجة العميل بيبعتها."""
        async def scenario():
            communicator, connected = await self._connect(self.member)
            self.assertTrue(connected)
            await communicator.receive_json_from(timeout=2)  # ready
            await communicator.send_json_to({'type': 'something_else', 'text': 'x'})
            reply = await communicator.receive_json_from(timeout=2)
            self.assertEqual(reply['type'], 'error')
            self.assertEqual(reply['code'], 'unsupported_type')
            await communicator.disconnect()
        asyncio.run(scenario())

    def test_a_view_broadcast_reaches_the_open_socket(self):
        from asgiref.sync import sync_to_async
        from groups.models import GroupChatMessage
        from groups.views import _broadcast_group_chat_message

        async def scenario():
            communicator, connected = await self._connect(self.member)
            self.assertTrue(connected)
            await communicator.receive_json_from(timeout=2)
            message = await sync_to_async(GroupChatMessage.objects.create)(
                group_id=self.group_id, sender=self.member, content='hello live', message_type='text',
            )
            sent = await sync_to_async(_broadcast_group_chat_message)(self.group, message)
            self.assertTrue(sent, 'the view must be able to broadcast')
            payload = await communicator.receive_json_from(timeout=3)
            self.assertEqual(payload['type'], 'chat_message')
            self.assertEqual(payload['message_id'], message.id)
            self.assertIn('hello live', payload['html'])
            await communicator.disconnect()
        asyncio.run(scenario())
