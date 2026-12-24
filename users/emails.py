import logging

from django.conf import settings
from django.core.mail import send_mail

from . import tokens

logger = logging.getLogger(__name__)

# The messages never include names: an impostor chooses those, and could use them
# to put their own words in an email we send.
VERIFICATION = """\
Someone registered an account with this email address.

If it was you, confirm the address within 24 hours. You will need the password you chose.
If it wasn't you, ignore this email.
"""


PASSWORD_RESET = """\
Someone asked to reset the password of the account with this email address.

If it was you, choose a new password within 24 hours. This logs you out everywhere else.
If it wasn't you, ignore this email. Your password stays the same.
"""


def send_verification(user):
    token = tokens.make_token(user, tokens.email_verification)
    _send(user, 'Confirm your email address', VERIFICATION, 'verify-email', token)


def send_password_reset(user):
    token = tokens.make_token(user, tokens.password_reset)
    _send(user, 'Reset your password', PASSWORD_RESET, 'reset-password', token)


def _send(user, subject, text, page, token):
    if settings.FRONTEND_URL:
        # In the fragment, which browsers keep out of server logs and referrers.
        action = f'{settings.FRONTEND_URL}/{page}#token={token}'
    else:
        action = f'Your token:\n{token}'
    try:
        send_mail(subject, f'{text}\n{action}\n', None, [user.email])
    except Exception:
        # The account is fine and the user can ask for another email.
        logger.exception('Could not send the "%s" email to user %s', subject, user.pk)
