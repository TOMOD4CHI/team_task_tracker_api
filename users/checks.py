import os

from django.conf import settings
from django.core.checks import Tags, Warning, register


@register(Tags.security, deploy=True)
def email_is_configured(app_configs, **kwargs):
    if os.environ.get('EMAIL_HOST') or settings.EMAIL_SERVICE or settings.DEBUG:
        return []
    return [Warning(
        'EMAIL_HOST is not set, so new users cannot verify their email and log in.',
        id='users.W001',
    )]
