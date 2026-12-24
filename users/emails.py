import logging
from contextlib import nullcontext
from datetime import timedelta

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction

from outbox.emails import enqueue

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


def atomic_with_email():
    """Saves a change and the email about it together, when emails are queued.

    Sending directly can take seconds, too long to keep a transaction open.
    """
    return transaction.atomic() if settings.EMAIL_SERVICE else nullcontext()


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
    text = f'{text}\n{action}\n'
    if settings.EMAIL_SERVICE:
        lifetime = timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT)
        enqueue(user.email, subject, text, lifetime)
        return
    try:
        send_mail(subject, text, None, [user.email])
    except Exception:
        # The account is fine and the user can ask for another email.
        logger.exception('Could not send the "%s" email to user %s', subject, user.pk)
