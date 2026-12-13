"""E38B — اللايف بصلاحيات: anonymous ومش عضو بيترفضوا، والعضو بيدخل."""
import asyncio
import json

from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.backends.db import SessionStore
from django.test import TransactionTestCase


class LiveStreamConsumerTests(TransactionTestCase):
    def setUp(self):
        from django.contrib.auth import get_user_model
        from django.utils import timezone
        from groups.models import (CurriculumCategory, GroupCapacityPlan, GroupMembership,
                                   GroupSubscription, TeacherGroup)
        from workshops.models import LiveSession

        User = get_user_model()
        self.teacher = User.objects.create_user(username='live-teacher', password='x', role='instructor')
        self.member = User.objects.create_user(username='live-member', password='x')
        self.outsider = User.objects.create_user(username='live-outsider', password='x')
        category = CurriculumCategory.objects.create(country='EG', stage='sec', grade='2')
        self.group = TeacherGroup.objects.create(
            teacher=self.teacher, name='Live group', is_active=True, category=category,
        )
        GroupMembership.objects.create(student=self.member, group=self.group)
        plan = GroupCapacityPlan.objects.create(max_students=30, monthly_price='100.00')
        GroupSubscription.objects.create(group=self.group, status='active', plan=plan)
        now = timezone.now()
        self.session = LiveSession.objects.create(
            title='Group live', instructor=self.teacher, group=self.group,
            start_time=now, end_time=now, is_active=True,
        )

    async def _connect(self, user):
        from Eduvia.asgi import application
        session = SessionStore()
        await database_sync_to_async(session.save)()
        communicator = WebsocketCommunicator(application, '/ws/live/%d/' % self.session.id)
        communicator.scope['user'] = user
        communicator.scope['session'] = session
        communicator.scope['cookies'] = {}
        connected, _ = await communicator.connect()
        return communicator, connected

    def test_an_anonymous_socket_is_refused(self):
        async def scenario():
            communicator, connected = await self._connect(AnonymousUser())
            self.assertFalse(connected, 'anonymous must not open a live socket')
        asyncio.run(scenario())

    def test_a_non_member_is_refused(self):
        async def scenario():
            communicator, connected = await self._connect(self.outsider)
            self.assertFalse(connected, 'a non-member must not open a live socket')
        asyncio.run(scenario())

    def test_a_group_member_connects_and_is_not_the_host(self):
        async def scenario():
            communicator, connected = await self._connect(self.member)
            self.assertTrue(connected)
            ready = json.loads(await communicator.receive_from(timeout=2))
            self.assertEqual(ready['type'], 'ready')
            self.assertFalse(ready['is_host'])
            await communicator.disconnect()
        asyncio.run(scenario())

    def test_a_member_cannot_broadcast_arbitrary_json(self):
        async def scenario():
            communicator, connected = await self._connect(self.member)
            self.assertTrue(connected)
            await communicator.receive_from(timeout=2)  # ready
            await communicator.send_json_to({'type': 'anything_at_all', 'text': 'x'})
            reply = json.loads(await communicator.receive_from(timeout=2))
            self.assertEqual(reply['code'], 'unsupported_type')
            await communicator.disconnect()
        asyncio.run(scenario())

    def test_a_member_cannot_post_chat_into_a_live_session(self):
        async def scenario():
            communicator, connected = await self._connect(self.member)
            self.assertTrue(connected)
            await communicator.receive_from(timeout=2)
            await communicator.send_json_to({'type': 'chat', 'payload': 'hello'})
            reply = json.loads(await communicator.receive_from(timeout=2))
            self.assertEqual(reply['code'], 'host_only')
            await communicator.disconnect()
        asyncio.run(scenario())

    def test_the_host_can_post_and_a_member_receives_it(self):
        async def scenario():
            host, host_ok = await self._connect(self.teacher)
            member, member_ok = await self._connect(self.member)
            self.assertTrue(host_ok and member_ok)
            await host.receive_from(timeout=2)
            await member.receive_from(timeout=2)
            await host.send_json_to({'type': 'chat', 'payload': 'welcome'})
            got = json.loads(await member.receive_from(timeout=3))
            self.assertEqual(got['type'], 'chat')
            self.assertEqual(got['payload'], 'welcome')
            await host.disconnect()
            await member.disconnect()
        asyncio.run(scenario())

    def test_an_unknown_session_is_refused(self):
        async def scenario():
            from Eduvia.asgi import application
            session = SessionStore()
            await database_sync_to_async(session.save)()
            communicator = WebsocketCommunicator(application, '/ws/live/999999/')
            communicator.scope['user'] = self.member
            communicator.scope['session'] = session
            communicator.scope['cookies'] = {}
            connected, _ = await communicator.connect()
            self.assertFalse(connected)
        asyncio.run(scenario())
