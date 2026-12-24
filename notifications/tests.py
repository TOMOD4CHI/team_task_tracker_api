import hashlib
import json
from unittest.mock import patch

from asgiref.sync import sync_to_async
from channels.testing import WebsocketCommunicator
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase, TransactionTestCase, override_settings
from redis import RedisError
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from mysite.asgi import application
from projects.models import Membership, Project
from tasks.models import Comment, Task

User = get_user_model()


@override_settings(
    LIVE_SERVICE=False,
    CHANNEL_LAYERS={'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}},
)
class LiveUpdateTests(TransactionTestCase):
    """Drives the REST API and listens on the socket, as two clients would."""

    def setUp(self):
        self.owner, self.member, self.outsider = (
            User.objects.create_user(name, f'{name}@example.com', 'pw')
            for name in ('owner', 'member', 'outsider')
        )
        self.tokens = {
            user: Token.objects.create(user=user).key
            for user in (self.owner, self.member, self.outsider)
        }
        self.project = self.make_project('Site')
        Membership.objects.create(user=self.member, project=self.project)
        self.task = self.make_task(self.project)
        self.api = APIClient()
        self.api.force_authenticate(self.owner)

    def make_project(self, title):
        project = Project.objects.create(title=title, description='x')
        Membership.objects.create(user=self.owner, project=project, role='owner')
        return project

    def make_task(self, project):
        return Task.objects.create(title='T', description='x', project=project, responsible=self.owner)

    async def call(self, method, path, data=None):
        return await sync_to_async(getattr(self.api, method))(path, data)

    def socket(self, subprotocols):
        path = f'/ws/projects/{self.project.pk}/'
        return WebsocketCommunicator(application, path, subprotocols=subprotocols)

    async def connect(self, user):
        socket = self.socket(['token', self.tokens[user]])
        connected, subprotocol = await socket.connect()
        self.assertTrue(connected)
        self.assertEqual(subprotocol, 'token')
        return socket

    async def test_task_events(self):
        socket = await self.connect(self.member)
        created = await self.call('post', '/api/tasks/', {
            'title': 'New', 'description': 'x',
            'project': self.project.pk, 'responsible': self.member.pk,
        })
        self.assertEqual(
            await socket.receive_json_from(), {'event': 'task.created', 'data': created.json()},
        )
        url = f"/api/tasks/{created.data['id']}/"
        updated = await self.call('patch', url, {'completed': True})
        self.assertEqual(
            await socket.receive_json_from(), {'event': 'task.updated', 'data': updated.json()},
        )
        await self.call('delete', url)
        self.assertEqual(
            await socket.receive_json_from(),
            {'event': 'task.deleted', 'data': {'id': created.data['id']}},
        )
        await socket.disconnect()

    async def test_comment_events_name_their_task(self):
        socket = await self.connect(self.member)
        url = f'/api/tasks/{self.task.pk}/comments/'
        created = await self.call('post', url, {'content': 'hi'})
        self.assertEqual(await socket.receive_json_from(), {
            'event': 'comment.created', 'data': {**created.json(), 'task': self.task.pk},
        })
        url = f"{url}{created.data['id']}/"
        await self.call('patch', url, {'content': 'edited'})
        event = await socket.receive_json_from()
        self.assertEqual((event['event'], event['data']['content']), ('comment.updated', 'edited'))
        await self.call('delete', url)
        self.assertEqual(await socket.receive_json_from(), {
            'event': 'comment.deleted', 'data': {'id': created.data['id'], 'task': self.task.pk},
        })
        await socket.disconnect()

    async def test_connection_needs_a_valid_token_of_a_member(self):
        for subprotocols in (
            [], ['token'], ['token', 'wrong'], [self.tokens[self.member]],
            ['token', self.tokens[self.outsider]],
        ):
            with self.subTest(subprotocols):
                connected, _ = await self.socket(subprotocols).connect()
                self.assertFalse(connected)

    async def test_leaves_connections_to_the_go_service_when_it_is_used(self):
        with override_settings(LIVE_SERVICE=True):
            connected, _ = await self.socket(['token', self.tokens[self.member]]).connect()
        self.assertFalse(connected)

    async def test_other_projects_stay_silent(self):
        socket = await self.connect(self.owner)
        other = await sync_to_async(self.make_project)('Other')
        task = await sync_to_async(self.make_task)(other)
        await self.call('patch', f'/api/tasks/{task.pk}/', {'title': 'x'})
        self.assertTrue(await socket.receive_nothing())
        await socket.disconnect()

    async def assert_closed_instead_of_updated(self, socket):
        await self.call('patch', f'/api/tasks/{self.task.pk}/', {'title': 'secret'})
        output = await socket.receive_output()
        self.assertEqual((output['type'], output.get('code')), ('websocket.close', 4403))

    async def test_removed_member_gets_no_further_events(self):
        socket = await self.connect(self.member)
        await self.call('delete', f'/api/projects/{self.project.pk}/members/{self.member.pk}/')
        await self.assert_closed_instead_of_updated(socket)

    async def test_logged_out_user_gets_no_further_events(self):
        socket = await self.connect(self.member)
        await Token.objects.filter(user=self.member).adelete()
        await self.assert_closed_instead_of_updated(socket)

    def test_change_is_saved_even_if_broadcasting_fails(self):
        with (
            patch('channels.layers.InMemoryChannelLayer.group_send', side_effect=OSError('down')),
            self.assertLogs('django', 'ERROR'),
        ):
            response = self.api.post(f'/api/tasks/{self.task.pk}/comments/', {'content': 'hi'})
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Comment.objects.count(), 1)


@override_settings(LIVE_SERVICE=True)
class LiveServiceTests(TestCase):
    """What the Go service in live/ is told. Its own tests cover the rest."""

    def setUp(self):
        self.project = Project.objects.create(title='Site', description='x')
        self.owner = self.make_user('owner')
        Membership.objects.create(user=self.owner, project=self.project, role='owner')
        self.api = APIClient()
        self.api.force_authenticate(self.owner)

    def make_user(self, name, **fields):
        user = User.objects.create_user(name, f'{name}@example.com', 'pw', **fields)
        Token.objects.create(user=user)
        return user

    def create_task(self, **mock):
        with (
            patch('notifications.events.redis_client') as client,
            self.captureOnCommitCallbacks(execute=True),
        ):
            client.return_value.publish.configure_mock(**mock)
            response = self.api.post('/api/tasks/', {
                'title': 'T', 'description': 'x',
                'project': self.project.pk, 'responsible': self.owner.pk,
            })
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        channel, message = client.return_value.publish.call_args.args
        self.assertEqual(channel, 'live-updates')
        return response, json.loads(message)

    def test_message_matches_the_example_the_service_is_tested_with(self):
        example = json.loads((settings.BASE_DIR / 'live/testdata/event.v1.json').read_text())
        response, message = self.create_task()
        self.assertEqual(message['version'], example['version'])
        self.assertEqual(
            {name: type(value) for name, value in message.items()},
            {name: type(value) for name, value in example.items()},
        )
        self.assertEqual(message['project'], self.project.pk)
        self.assertEqual(message['event'], {'event': 'task.created', 'data': response.json()})

    def test_only_active_logged_in_members_may_read(self):
        member, inactive, logged_out = (
            self.make_user(name) for name in ('member', 'inactive', 'logged_out')
        )
        self.make_user('outsider')
        for user in (member, inactive, logged_out):
            Membership.objects.create(user=user, project=self.project)
        User.objects.filter(pk=inactive.pk).update(is_active=False)
        logged_out.auth_token.delete()
        _, message = self.create_task()
        self.assertCountEqual(message['readers'], [
            hashlib.sha256(user.auth_token.key.encode()).hexdigest()
            for user in (self.owner, member)
        ])

    def test_change_is_saved_even_if_publishing_fails(self):
        with self.assertLogs('django', 'ERROR'):
            self.create_task(side_effect=RedisError('down'))
        self.assertEqual(Task.objects.count(), 1)
