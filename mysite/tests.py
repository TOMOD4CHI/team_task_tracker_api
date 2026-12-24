import json
import os
import subprocess
import sys
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase
from rest_framework import status
from rest_framework.test import APITestCase

from projects.tests import ProjectAPITestCase
from tasks.models import Comment, Task

NAMES = [
    'DEBUG', 'ALLOWED_HOSTS', 'CSRF_TRUSTED_ORIGINS', 'SECURE_SSL_REDIRECT',
    'SESSION_COOKIE_SECURE', 'CSRF_COOKIE_SECURE', 'SECURE_HSTS_SECONDS',
    'SECURE_PROXY_SSL_HEADER', 'CHANNEL_LAYERS', 'CACHES',
    'MIDDLEWARE', 'STORAGES', 'DATABASES',
]
SCRIPT = f"""
import json
from mysite import settings
print(json.dumps({{name: getattr(settings, name, None) for name in {NAMES}}}, default=str))
"""


class EnvironmentSettingsTests(SimpleTestCase):
    """Loads settings.py in a fresh process, since it reads the environment once."""

    def load(self, **env):
        # Blank values rather than missing ones, so a local .env can't fill them in.
        blank = dict.fromkeys(
            ['SECRET_KEY', 'DEBUG', 'ALLOWED_HOSTS', 'CSRF_TRUSTED_ORIGINS',
             'NUM_PROXIES', 'SECURE_HSTS_SECONDS', 'REDIS_URL',
             'DATABASE_URL', 'EMAIL_SERVICE', 'LIVE_SERVICE'], '',
        )
        return subprocess.run(
            [sys.executable, '-c', SCRIPT], cwd=settings.BASE_DIR,
            env={**os.environ, **blank, **env}, capture_output=True, text=True,
        )

    def test_refuses_to_start_without_secret_key(self):
        result = self.load()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('SECRET_KEY', result.stderr)

    def test_production_is_the_default_and_enforces_https(self):
        result = self.load(
            SECRET_KEY='x', ALLOWED_HOSTS='a.com, b.com', CSRF_TRUSTED_ORIGINS='https://a.com',
        )
        values = json.loads(result.stdout)
        self.assertIs(values['DEBUG'], False)
        self.assertEqual(values['ALLOWED_HOSTS'], ['a.com', 'b.com'])
        self.assertEqual(values['CSRF_TRUSTED_ORIGINS'], ['https://a.com'])
        for name in ('SECURE_SSL_REDIRECT', 'SESSION_COOKIE_SECURE', 'CSRF_COOKIE_SECURE'):
            self.assertIs(values[name], True, name)
        self.assertGreater(values['SECURE_HSTS_SECONDS'], 0)
        self.assertIsNone(values['SECURE_PROXY_SSL_HEADER'])

    def test_forwarded_protocol_is_only_trusted_behind_a_proxy(self):
        values = json.loads(self.load(SECRET_KEY='x', NUM_PROXIES='1').stdout)
        self.assertEqual(values['SECURE_PROXY_SSL_HEADER'], ['HTTP_X_FORWARDED_PROTO', 'https'])

    def test_database_url_selects_the_database(self):
        def database(**env):
            return json.loads(self.load(DEBUG='True', **env).stdout)['DATABASES']['default']

        self.assertEqual(database()['ENGINE'], 'django.db.backends.sqlite3')

        postgres = database(DATABASE_URL='postgres://ana:p%40ss@db:5433/tracker?sslmode=require')
        self.assertEqual(postgres['ENGINE'], 'django.db.backends.postgresql')
        self.assertEqual(
            [postgres[name] for name in ('USER', 'PASSWORD', 'HOST', 'PORT', 'NAME')],
            ['ana', 'p@ss', 'db', 5433, 'tracker'],
        )
        self.assertEqual(postgres['OPTIONS'], {'sslmode': 'require'})

    def test_static_files_are_served_by_the_app_only_in_production(self):
        production = json.loads(self.load(SECRET_KEY='x').stdout)
        self.assertEqual(production['MIDDLEWARE'][:2], [
            'django.middleware.security.SecurityMiddleware',
            'whitenoise.middleware.WhiteNoiseMiddleware',
        ])
        self.assertIn('Manifest', production['STORAGES']['staticfiles']['BACKEND'])

        # Needs no collectstatic during development.
        self.assertNotIn('whitenoise', self.load(DEBUG='True').stdout)

    def test_debug_works_without_configuration_over_http(self):
        values = json.loads(self.load(DEBUG='True').stdout)
        self.assertIs(values['DEBUG'], True)
        self.assertFalse(values['SECURE_SSL_REDIRECT'])

    def test_go_services_need_redis(self):
        for service in ('EMAIL_SERVICE', 'LIVE_SERVICE'):
            with self.subTest(service):
                result = self.load(DEBUG='True', **{service: 'True'})
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('REDIS_URL', result.stderr)

    def test_redis_is_shared_by_live_updates_and_rate_limits(self):
        values = json.loads(self.load(DEBUG='True', REDIS_URL='redis://r:6379/0').stdout)
        self.assertIn('Redis', values['CHANNEL_LAYERS']['default']['BACKEND'])
        self.assertIn('Redis', values['CACHES']['default']['BACKEND'])

        values = json.loads(self.load(DEBUG='True').stdout)
        self.assertIn('InMemory', values['CHANNEL_LAYERS']['default']['BACKEND'])


class ConflictTests(APITestCase):
    def test_losing_a_uniqueness_race_is_a_conflict_not_a_crash(self):
        """Two simultaneous registrations both pass validation; the database rejects one."""
        data = {'username': 'ana', 'email': 'ana@example.com', 'password': 'c0rrect-horse'}
        url = '/api/auth/register/'
        self.assertEqual(self.client.post(url, data).status_code, status.HTTP_201_CREATED)
        with (
            patch('django.db.models.query.QuerySet.exists', return_value=False),
            self.assertLogs('mysite.exceptions', 'WARNING'),
        ):
            response = self.client.post(url, data)
        self.assertEqual(response.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(get_user_model().objects.count(), 1)


class BrowsableAPITests(ProjectAPITestCase):
    """The HTML pages run code that JSON requests never reach."""

    def test_every_page_renders(self):
        task = Task.objects.create(
            title='T', description='x', project=self.project, responsible=self.member,
        )
        comment = Comment.objects.create(task=task, author=self.member, content='hi')
        task_url = f'/api/tasks/{task.pk}/'
        project_urls = [
            self.url, self.members_url, task_url,
            f'{task_url}comments/', f'{task_url}comments/{comment.pk}/',
        ]
        cases = [
            *((user, url, 200) for user in (self.owner, self.member) for url in (
                '/api/auth/me/', '/api/projects/', '/api/tasks/', *project_urls,
            )),
            *((self.outsider, url, 404) for url in project_urls),
            (self.owner, self.member_url(self.member), 405),
            (self.owner, '/api/auth/login/', 405),
        ]
        for user, url, expected in cases:
            with self.subTest(user=user.username, url=url):
                response = self.as_user(user).get(url, HTTP_ACCEPT='text/html')
                self.assertEqual(response.status_code, expected)
                self.assertContains(response, '<html', status_code=expected)

    def test_members_page_shows_the_outcome_of_a_form(self):
        for email, expected in ((self.outsider.email, 201), ('nobody@example.com', 400)):
            with self.subTest(email):
                response = self.as_user(self.owner).post(
                    self.members_url, {'email': email}, HTTP_ACCEPT='text/html',
                )
                self.assertEqual(response.status_code, expected)


class ContentSecurityPolicyTests(APITestCase):
    def test_every_response_forbids_inline_and_foreign_scripts(self):
        for url in ('/api/projects/', '/admin/login/', '/missing/'):
            with self.subTest(url):
                policy = self.client.get(url).headers['Content-Security-Policy']
                self.assertIn("default-src 'self'", policy)
                self.assertIn("script-src 'self'", policy.split('; '))


class BrandingTests(ProjectAPITestCase):
    def test_pages_show_the_name_and_logo(self):
        admin = get_user_model().objects.create_superuser('root', 'root@example.com', 'pw')
        self.client.force_login(admin)
        for url in (
            '/api/projects/', '/api/auth/login/', '/admin/', '/admin/tasks/task/',
            '/admin/tasks/task/add/', f'/admin/users/customuser/{admin.pk}/password/',
        ):
            with self.subTest(url):
                page = self.client.get(url, HTTP_ACCEPT='text/html').content.decode()
                self.assertIn('rel="icon"', page)
                self.assertIn('branding/logo.svg" alt=""', page)
                self.assertRegex(page, r'<title>[^<]*Team Task Tracker\s*</title>')
                self.assertNotIn('Django REST framework', page)
                self.assertNotIn('Django administration', page)

    def test_favicon_path_leads_to_the_icon(self):
        response = self.client.get('/favicon.ico')
        self.assertRedirects(
            response, '/static/branding/favicon.ico', fetch_redirect_response=False,
        )
