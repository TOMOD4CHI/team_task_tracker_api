import json
import os
import subprocess
import sys

from django.conf import settings
from django.test import SimpleTestCase

NAMES = [
    'DEBUG', 'ALLOWED_HOSTS', 'CSRF_TRUSTED_ORIGINS', 'SECURE_SSL_REDIRECT',
    'SESSION_COOKIE_SECURE', 'CSRF_COOKIE_SECURE', 'SECURE_HSTS_SECONDS',
    'SECURE_PROXY_SSL_HEADER', 'CHANNEL_LAYERS', 'CACHES',
]
SCRIPT = f"""
import json
from mysite import settings
print(json.dumps({{name: getattr(settings, name, None) for name in {NAMES}}}))
"""


class EnvironmentSettingsTests(SimpleTestCase):
    """Loads settings.py in a fresh process, since it reads the environment once."""

    def load(self, **env):
        # Blank values rather than missing ones, so a local .env can't fill them in.
        blank = dict.fromkeys(
            ['SECRET_KEY', 'DEBUG', 'ALLOWED_HOSTS', 'CSRF_TRUSTED_ORIGINS',
             'NUM_PROXIES', 'SECURE_HSTS_SECONDS', 'REDIS_URL'], '',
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

    def test_debug_works_without_configuration_over_http(self):
        values = json.loads(self.load(DEBUG='True').stdout)
        self.assertIs(values['DEBUG'], True)
        self.assertFalse(values['SECURE_SSL_REDIRECT'])

    def test_redis_is_shared_by_live_updates_and_rate_limits(self):
        values = json.loads(self.load(DEBUG='True', REDIS_URL='redis://r:6379/0').stdout)
        self.assertIn('Redis', values['CHANNEL_LAYERS']['default']['BACKEND'])
        self.assertIn('Redis', values['CACHES']['default']['BACKEND'])

        values = json.loads(self.load(DEBUG='True').stdout)
        self.assertIn('InMemory', values['CHANNEL_LAYERS']['default']['BACKEND'])
