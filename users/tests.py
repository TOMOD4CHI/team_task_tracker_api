from django.contrib.auth import get_user_model
from rest_framework import status
from rest_framework.authtoken.models import Token
from rest_framework.test import APITestCase

User = get_user_model()

PASSWORD = 'c0rrect-horse-battery'


class RegisterTests(APITestCase):
    url = '/api/auth/register/'

    def register(self, **overrides):
        data = {'username': 'ana', 'email': 'ana@example.com', 'password': PASSWORD}
        return self.client.post(self.url, {**data, **overrides})

    def test_creates_user_and_returns_usable_token(self):
        response = self.register()
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertNotIn('password', response.data['user'])
        self.assertTrue(User.objects.get(username='ana').check_password(PASSWORD))

        self.client.credentials(HTTP_AUTHORIZATION=f"Token {response.data['token']}")
        self.assertEqual(self.client.get('/api/auth/me/').data['username'], 'ana')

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
        self.register(is_staff=True, is_superuser=True)
        user = User.objects.get(username='ana')
        self.assertFalse(user.is_staff or user.is_superuser)


class SessionTests(APITestCase):
    def setUp(self):
        self.user = User.objects.create_user('ana', 'Ana@example.com', PASSWORD)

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
