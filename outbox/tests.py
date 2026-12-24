import json
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from redis import RedisError
from rest_framework import status

from users.tests import PASSWORD, AuthAPITestCase

from .emails import enqueue
from .models import OutboxEmail
from .relay import relay_batch


class ContractTests(TestCase):
    def test_message_matches_the_example_the_mailer_is_tested_with(self):
        example = json.loads(
            (settings.BASE_DIR / 'mailer/testdata/email.v1.json').read_text(),
        )
        enqueue('ana@example.com', 'Hi', 'Text', timedelta(hours=1))
        message = OutboxEmail.objects.get().message
        self.assertEqual(message['version'], example['version'])
        self.assertEqual(
            {name: type(value) for name, value in message.items()},
            {name: type(value) for name, value in example.items()},
        )
        for expires_at in (message['expires_at'], example['expires_at']):
            datetime.strptime(expires_at, '%Y-%m-%dT%H:%M:%SZ')


class RelayTests(TestCase):
    def setUp(self):
        for number in range(3):
            enqueue(f'{number}@example.com', 'Hi', 'Text', timedelta(hours=1))
        self.redis = Mock()

    def sent(self):
        return [json.loads(c.args[1]['message'])['to'] for c in self.redis.xadd.call_args_list]

    def test_hands_over_the_oldest_first_and_forgets_them(self):
        self.assertEqual(relay_batch(self.redis, size=2), 2)
        self.assertEqual(self.sent(), ['0@example.com', '1@example.com'])
        self.assertEqual(relay_batch(self.redis, size=2), 1)
        self.assertEqual(relay_batch(self.redis, size=2), 0)
        self.assertFalse(OutboxEmail.objects.exists())

    def test_keeps_everything_when_redis_fails(self):
        self.redis.xadd.side_effect = [None, RedisError('down')]
        with self.assertRaises(RedisError):
            relay_batch(self.redis)
        self.assertEqual(OutboxEmail.objects.count(), 3)


@override_settings(EMAIL_SERVICE=True)
class AccountEmailTests(AuthAPITestCase):
    data = {'username': 'ana', 'email': 'ana@example.com', 'password': PASSWORD}

    def register(self):
        return self.client.post('/api/auth/register/', self.data)

    def test_registering_queues_the_email_instead_of_sending_it(self):
        self.assertEqual(self.register().status_code, status.HTTP_201_CREATED)
        self.assertEqual(mail.outbox, [])
        message = OutboxEmail.objects.get().message
        self.assertEqual(message['to'], 'ana@example.com')
        token = message['text'].strip().splitlines()[-1]
        response = self.client.post(
            '/api/auth/verify-email/', {'token': token, 'password': PASSWORD},
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_account_and_email_are_saved_together_or_not_at_all(self):
        self.client.raise_request_exception = False
        with (
            patch('outbox.emails.OutboxEmail.objects.create', side_effect=RuntimeError),
            self.assertLogs('django.request', 'ERROR'),
        ):
            self.assertEqual(self.register().status_code, 500)
        self.assertFalse(get_user_model().objects.exists())
