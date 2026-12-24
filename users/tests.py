from datetime import datetime, timedelta
from io import BytesIO
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

from . import tokens

User = get_user_model()

PASSWORD = 'c0rrect-horse-battery'


# In memory, so that clearing it never flushes a developer's Redis.
@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}})
@override_settings(EMAIL_SERVICE=False)
class AuthAPITestCase(APITestCase):
    def setUp(self):
        cache.clear()  # throttle counters outlive a test


class RegisterTests(AuthAPITestCase):
    url = '/api/auth/register/'

    def register(self, **overrides):
        data = {'username': 'ana', 'email': 'ana@example.com', 'password': PASSWORD}
        return self.client.post(self.url, {**data, **overrides})

    def test_creates_unverified_user_and_mails_a_token(self):
        response = self.register(username='bob', email='Bob@example.com')
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertNotIn('token', response.data)
        self.assertNotIn('password', response.data['user'])
        user = User.objects.get(username='bob')
        self.assertTrue(user.check_password(PASSWORD))
        self.assertFalse(user.email_verified)
        self.assertEqual([m.to for m in mail.outbox], [['bob@example.com']])

    def test_account_survives_a_mail_outage(self):
        with (
            patch('users.emails.send_mail', side_effect=OSError('down')),
            self.assertLogs('users.emails', 'ERROR'),
        ):
            self.assertEqual(self.register().status_code, status.HTTP_201_CREATED)

    def test_rejects_weak_password(self):
        response = self.register(password='12345')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('password', response.data)

    def test_rejects_password_similar_to_username(self):
        response = self.register(username='anastasia', password='anastasia1')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('password', response.data)

    def test_email_is_unique_regardless_of_case(self):
        self.register()
        response = self.register(username='other', email='ANA@Example.com')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('email', response.data)

    def test_cannot_self_promote_to_staff(self):
        self.register(is_staff=True, is_superuser=True, email_verified=True)
        user = User.objects.get(username='ana')
        self.assertFalse(user.is_staff or user.is_superuser or user.email_verified)


class SessionTests(AuthAPITestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user(
            'ana', 'Ana@example.com', PASSWORD, email_verified=True,
        )

    def login(self, email='ana@example.com', password=PASSWORD):
        return self.client.post('/api/auth/login/', {'email': email, 'password': password})

    def test_login_with_email_ignores_case(self):
        response = self.login('ANA@example.com')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['token'], self.user.auth_token.key)

    def test_login_works_when_client_sends_a_stale_token(self):
        self.client.credentials(HTTP_AUTHORIZATION='Token revoked')
        self.assertEqual(self.login().status_code, status.HTTP_200_OK)

    def test_login_rejects_bad_credentials_and_inactive_users(self):
        self.assertEqual(self.login(password='nope').status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.login('x@example.com').status_code, status.HTTP_400_BAD_REQUEST)
        self.user.is_active = False
        self.user.save()
        self.assertEqual(self.login().status_code, status.HTTP_400_BAD_REQUEST)

    def test_logout_revokes_token(self):
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {self.login().data['token']}")
        self.assertEqual(self.client.post('/api/auth/logout/').status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Token.objects.exists())
        self.assertEqual(self.client.get('/api/auth/me/').status_code, status.HTTP_401_UNAUTHORIZED)

    def test_me_requires_authentication(self):
        self.assertEqual(self.client.get('/api/auth/me/').status_code, status.HTTP_401_UNAUTHORIZED)

    def test_me_updates_profile_but_not_email(self):
        self.client.force_authenticate(self.user)
        response = self.client.patch('/api/auth/me/', {'first_name': 'Ana', 'email': 'new@example.com'})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, 'Ana')
        self.assertEqual(self.user.email, 'ana@example.com')


def mailed_token():
    """The token on its own line at the end of the newest email."""
    return mail.outbox[-1].body.strip().splitlines()[-1].strip()


class EmailVerificationTests(AuthAPITestCase):
    url = '/api/auth/verify-email/'

    def setUp(self):
        super().setUp()
        data = {'username': 'ana', 'email': 'ana@example.com', 'password': PASSWORD}
        self.client.post('/api/auth/register/', data)
        self.user = User.objects.get()

    def verify(self, token=None, password=PASSWORD):
        return self.client.post(self.url, {'token': token or mailed_token(), 'password': password})

    def login(self, password=PASSWORD):
        return self.client.post('/api/auth/login/', {'email': self.user.email, 'password': password})

    def is_verified(self):
        self.user.refresh_from_db()
        return self.user.email_verified

    def test_login_needs_a_verified_email(self):
        response = self.login()
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('Verify your email', str(response.data))
        self.assertNotIn('Verify', str(self.login('wrong').data))

    def test_verifying_logs_in(self):
        response = self.verify()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(self.is_verified())
        self.assertEqual(self.login().data['token'], response.data['token'])

    def test_clicking_the_link_does_not_activate_an_impostors_account(self):
        response = self.verify(password='not-what-the-impostor-chose')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(self.is_verified())

    def test_bad_tokens_are_rejected(self):
        token = mailed_token()
        other = User.objects.create_user('bob', 'bob@example.com', PASSWORD)
        swapped = f"{tokens.make_token(other, tokens.email_verification).split('.')[0]}.{token.split('.')[1]}"
        for bad in ('x', '.', 'x.y', '////.a-b', token[:-1], swapped):
            with self.subTest(bad):
                self.assertEqual(self.verify(bad).status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(User.objects.filter(email_verified=True).exists())

    def test_token_works_once_and_expires(self):
        token = mailed_token()
        with patch(
            'django.contrib.auth.tokens.PasswordResetTokenGenerator._now',
            return_value=datetime.now() + timedelta(hours=25),
        ):
            self.assertEqual(self.verify(token).status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self.verify(token).status_code, status.HTTP_200_OK)
        self.assertEqual(self.verify(token).status_code, status.HTTP_400_BAD_REQUEST)

    def resend(self, email):
        return self.client.post(f'{self.url}resend/', {'email': email})

    def test_resend_answers_the_same_for_everyone(self):
        User.objects.create_user('bob', 'bob@example.com', PASSWORD, email_verified=True)
        mail.outbox.clear()
        answers = [self.resend(f'{name}@example.com') for name in ('ANA', 'bob', 'nobody')]
        self.assertEqual({a.status_code for a in answers}, {status.HTTP_202_ACCEPTED})
        self.assertEqual(len({str(a.data) for a in answers}), 1)
        self.assertEqual([m.to for m in mail.outbox], [['ana@example.com']])
        self.assertEqual(self.verify().status_code, status.HTTP_200_OK)

    def test_one_address_cannot_be_flooded(self):
        mail.outbox.clear()
        codes = [self.resend(email).status_code for email in ['ana@example.com'] * 5 + ['ANA@example.com']]
        self.assertEqual(codes, [202] * 5 + [429])
        self.assertEqual(self.resend('other@example.com').status_code, status.HTTP_202_ACCEPTED)
        self.assertEqual(len(mail.outbox), 5)

    @override_settings(FRONTEND_URL='https://app.example.com')
    def test_email_links_to_the_frontend_when_there_is_one(self):
        self.resend('ana@example.com')
        link = mailed_token()
        self.assertTrue(link.startswith('https://app.example.com/verify-email#token='))
        self.assertEqual(self.verify(link.split('=', 1)[1]).status_code, status.HTTP_200_OK)

    def test_superusers_start_verified(self):
        self.assertTrue(User.objects.create_superuser('root', 'r@example.com', PASSWORD).email_verified)


NEW_PASSWORD = 'a-brand-new-passphrase'


class PasswordTests(AuthAPITestCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user('ana', 'ana@example.com', PASSWORD, email_verified=True)
        self.old_token = Token.objects.create(user=self.user).key

    def request_reset(self, email='ana@example.com'):
        return self.client.post('/api/auth/password/reset/', {'email': email})

    def confirm(self, token=None, password=NEW_PASSWORD):
        return self.client.post('/api/auth/password/reset/confirm/', {
            'token': token or mailed_token(), 'new_password': password,
        })

    def change(self, current=PASSWORD, new=NEW_PASSWORD):
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.old_token}')
        return self.client.post(
            '/api/auth/password/change/', {'current_password': current, 'new_password': new},
        )

    def assert_password(self, password):
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(password))

    def assert_replaced_login(self, response):
        """The new password works, and whoever held the old token is out."""
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assert_password(NEW_PASSWORD)
        self.assertEqual(Token.objects.get().key, response.data['token'])
        self.assertNotEqual(response.data['token'], self.old_token)

    def test_reset(self):
        self.assertEqual(self.request_reset('ANA@example.com').status_code, status.HTTP_202_ACCEPTED)
        token = mailed_token()
        self.assert_replaced_login(self.confirm(token))
        self.assertEqual(self.confirm(token, 'yet-another-one').status_code, status.HTTP_400_BAD_REQUEST)
        self.assert_password(NEW_PASSWORD)

    def test_reset_request_answers_the_same_for_everyone(self):
        User.objects.create_user('gone', 'gone@example.com', PASSWORD, is_active=False)
        answers = [self.request_reset(f'{name}@example.com') for name in ('ana', 'gone', 'nobody')]
        self.assertEqual({a.status_code for a in answers}, {status.HTTP_202_ACCEPTED})
        self.assertEqual(len({str(a.data) for a in answers}), 1)
        self.assertEqual([m.to for m in mail.outbox], [['ana@example.com']])

    def test_real_owner_can_take_back_an_address_from_an_impostor(self):
        User.objects.filter(pk=self.user.pk).update(email_verified=False)
        self.user.refresh_from_db()
        verification = tokens.make_token(self.user, tokens.email_verification)
        self.request_reset()
        self.assert_replaced_login(self.confirm())
        self.assertTrue(self.user.email_verified)
        response = self.client.post(
            '/api/auth/verify-email/', {'token': verification, 'password': PASSWORD},
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_verification_token_cannot_reset_a_password(self):
        token = tokens.make_token(self.user, tokens.email_verification)
        self.assertEqual(self.confirm(token).status_code, status.HTTP_400_BAD_REQUEST)
        self.assert_password(PASSWORD)

    def test_change(self):
        self.assert_replaced_login(self.change())

    def test_change_needs_the_current_password(self):
        response = self.change(current='wrong')
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('current_password', response.data)
        self.assert_password(PASSWORD)

    def test_change_needs_a_login(self):
        response = self.client.post('/api/auth/password/change/', {})
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_new_password_must_be_strong(self):
        self.request_reset()
        for response in (self.confirm(password='12345'), self.change(new='ana@example')):
            self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
            self.assertIn('new_password', response.data)
        self.assert_password(PASSWORD)

    def test_guessing_the_current_password_is_throttled(self):
        codes = [self.change(current='wrong').status_code for _ in range(11)]
        self.assertEqual(codes, [400] * 10 + [429])

    @override_settings(FRONTEND_URL='https://app.example.com')
    def test_email_links_to_the_frontend_when_there_is_one(self):
        self.request_reset()
        self.assertIn('https://app.example.com/reset-password#token=', mailed_token())


@override_settings(STORAGES={
    **settings.STORAGES, 'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
})
class ProfilePictureTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user('ana', 'ana@example.com', PASSWORD)
        self.client.force_authenticate(self.user)

    def image(self, format='PNG', size=(4, 4), mode='RGB', **options):
        buffer = BytesIO()
        Image.new(mode, size).save(buffer, format, **options)
        return buffer.getvalue()

    def upload(self, content, name='me.png'):
        picture = SimpleUploadedFile(name, content)
        return self.client.patch('/api/auth/me/', {'profile_picture': picture}, format='multipart')

    def stored(self):
        self.user.refresh_from_db()
        return self.user.profile_picture

    def assert_rejected(self, response):
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn('profile_picture', response.data)
        self.assertFalse(self.stored())

    def test_accepted_formats_become_webp_under_a_random_name(self):
        for format, mode in (('PNG', 'RGBA'), ('PNG', 'P'), ('JPEG', 'CMYK'), ('WEBP', 'RGB')):
            with self.subTest(format=format, mode=mode):
                response = self.upload(self.image(format, mode=mode), 'my-secret-name.png')
                self.assertEqual(response.status_code, status.HTTP_200_OK)
                self.assertRegex(self.stored().name, r'^profile_pics/[0-9a-f]{32}\.webp$')
                self.assertEqual(Image.open(self.stored()).format, 'WEBP')

    def test_hidden_content_and_metadata_are_dropped(self):
        exif = Image.Exif()
        exif[0x010E] = 'taken at home'
        content = self.image('JPEG', exif=exif) + b'<script>alert(1)</script>'
        self.assertEqual(self.upload(content).status_code, status.HTTP_200_OK)
        with self.stored().open() as picture:
            saved = picture.read()
        self.assertNotIn(b'script', saved)
        self.assertNotIn(b'taken at home', saved)

    def test_orientation_is_applied_before_metadata_is_dropped(self):
        exif = Image.Exif()
        exif[0x0112] = 6  # rotated a quarter turn
        self.upload(self.image('JPEG', size=(40, 20), exif=exif))
        self.assertEqual(Image.open(self.stored()).size, (20, 40))

    def test_large_pictures_are_scaled_down(self):
        self.upload(self.image(size=(3000, 1500)))
        self.assertEqual(Image.open(self.stored()).size, (1024, 512))

    def test_other_files_are_rejected(self):
        for name, content in (
            ('x.gif', self.image('GIF')),
            ('x.png', self.image('GIF')),
            ('x.svg', b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>'),
            ('x.png', b'<script>alert(1)</script>'),
            ('x.png', self.image(size=(50, 50))[:60]),
        ):
            with self.subTest(name=name, content=content[:10]):
                self.assert_rejected(self.upload(content, name))

    def test_oversized_pictures_are_rejected(self):
        with patch('users.fields.MAX_BYTES', 10):
            self.assert_rejected(self.upload(self.image()))
        with patch('users.fields.MAX_PIXELS', 10):  # small file, huge once decoded
            self.assert_rejected(self.upload(self.image()))

    def test_picture_can_be_removed(self):
        self.upload(self.image())
        response = self.client.patch('/api/auth/me/', {'profile_picture': None}, format='json')
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(self.stored())


class ThrottleTests(AuthAPITestCase):
    def post_until_throttled(self, path, limit):
        """Vary X-Forwarded-For, which must not buy a client extra attempts."""
        for attempt in range(limit + 1):
            response = self.client.post(path, {}, HTTP_X_FORWARDED_FOR=f'10.0.0.{attempt}')
            expected = 400 if attempt < limit else 429
            self.assertEqual(response.status_code, expected, f'attempt {attempt + 1}')
        self.assertIn('Retry-After', response.headers)

    def test_login_is_throttled(self):
        self.post_until_throttled('/api/auth/login/', 10)

    def test_register_is_throttled(self):
        self.post_until_throttled('/api/auth/register/', 20)


class AdminLoginThrottleTests(AuthAPITestCase):
    def setUp(self):
        super().setUp()
        User.objects.create_superuser('root', 'root@example.com', PASSWORD)

    def login(self, password):
        return self.client.post(
            '/admin/login/?next=/admin/', {'username': 'root@example.com', 'password': password},
        )

    def test_admin_login_works(self):
        self.assertRedirects(self.login(PASSWORD), '/admin/')

    def test_correct_password_is_refused_once_over_the_limit(self):
        for _ in range(10):
            self.assertNotContains(self.login('wrong'), 'Too many')
        self.assertContains(self.login(PASSWORD), 'Too many login attempts')
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_admin_can_create_a_verified_user(self):
        self.login(PASSWORD)
        response = self.client.post('/admin/users/customuser/add/', {
            'email': 'new@example.com', 'email_verified': 'on', 'username': 'new',
            'usable_password': 'true', 'password1': PASSWORD, 'password2': PASSWORD,
        })
        self.assertEqual(response.status_code, status.HTTP_302_FOUND)
        self.assertTrue(User.objects.get(email='new@example.com').email_verified)

    def test_admin_and_api_share_one_allowance(self):
        for _ in range(10):
            self.login('wrong')
        response = self.client.post('/api/auth/login/', {})
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
