from unittest.mock import patch

from asgiref.sync import sync_to_async
from channels.testing import WebsocketCommunicator
from django.contrib.auth import get_user_model
from django.test import TransactionTestCase, override_settings
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from mysite.asgi import application
from projects.models import Membership, Project
from tasks.models import Comment, Task

User = get_user_model()


@override_settings(CHANNEL_LAYERS={'default': {'BACKEND': 'channels.layers.InMemoryChannelLayer'}})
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
