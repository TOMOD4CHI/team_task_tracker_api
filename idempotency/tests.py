from datetime import timedelta
from unittest.mock import patch

from django.test import override_settings
from django.utils import timezone
from rest_framework import status

from projects.models import Membership, Project
from projects.tests import ProjectAPITestCase
from tasks.models import Comment, Task

from .models import IdempotencyKey


class IdempotentCreateTests(ProjectAPITestCase):
    def setUp(self):
        super().setUp()
        self.as_user(self.member)
        self.payload = {
            'title': 'T', 'description': 'x',
            'project': self.project.pk, 'responsible': self.member.pk,
        }

    def post(self, path='/api/tasks/', data=None, key='abc'):
        headers = {'Idempotency-Key': key} if key else {}
        return self.client.post(path, data or self.payload, headers=headers)

    def test_retry_returns_the_first_result_for_every_create(self):
        task = Task.objects.create(**{
            **self.payload, 'project': self.project, 'responsible': self.member,
        })
        for path, data, model in (
            ('/api/tasks/', self.payload, Task),
            ('/api/projects/', {'title': 'P', 'description': 'x'}, Project),
            (f'/api/tasks/{task.pk}/comments/', {'content': 'hi'}, Comment),
        ):
            with self.subTest(path):
                first = self.post(path, data, key=path)
                count = model.objects.count()
                retry = self.post(path, data, key=path)
                self.assertEqual(first.status_code, status.HTTP_201_CREATED)
                self.assertEqual((retry.status_code, retry.data), (first.status_code, first.data))
                self.assertEqual(retry.headers['Idempotency-Replayed'], 'true')
                self.assertEqual(model.objects.count(), count)

    def test_retry_is_not_broadcast_again(self):
        for live_service, send in ((False, 'send_to_channels'), (True, 'send_to_service')):
            with (
                self.subTest(send),
                override_settings(LIVE_SERVICE=live_service),
                patch(f'notifications.events.{send}') as send,
            ):
                for _ in range(2):
                    with self.captureOnCommitCallbacks(execute=True):
                        self.post(key=str(live_service))
                self.assertEqual(send.call_count, 1)

    def test_without_a_key_or_with_another_key_creates_again(self):
        for key in (None, None, 'a', 'b'):
            self.post(key=key)
        self.assertEqual(Task.objects.count(), 4)

    def test_keys_belong_to_one_user(self):
        self.post()
        self.as_user(self.owner)
        self.assertNotIn('Idempotency-Replayed', self.post().headers)
        self.assertEqual(Task.objects.count(), 2)

    def test_key_cannot_be_reused_for_a_different_request(self):
        self.post()
        response = self.post(data={**self.payload, 'title': 'Other'})
        self.assertEqual(response.status_code, status.HTTP_422_UNPROCESSABLE_ENTITY)
        self.assertEqual(Task.objects.count(), 1)

    def test_rejected_request_does_not_use_up_the_key(self):
        response = self.post(data={**self.payload, 'title': ''})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.post().status_code, status.HTTP_201_CREATED)

    def test_retry_after_losing_access_reveals_nothing(self):
        self.post()
        Membership.objects.filter(user=self.member).delete()
        self.assertEqual(self.post().status_code, status.HTTP_404_NOT_FOUND)

    def test_overlong_key_is_rejected(self):
        self.assertEqual(self.post(key='x' * 256).status_code, status.HTTP_400_BAD_REQUEST)

    def test_keys_expire_after_a_day(self):
        self.post()
        IdempotencyKey.objects.update(created_at=timezone.now() - timedelta(hours=25))
        self.assertNotIn('Idempotency-Replayed', self.post().headers)
        self.assertEqual(IdempotencyKey.objects.count(), 1)
