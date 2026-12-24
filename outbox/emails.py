import uuid

from django.utils import timezone

from .models import OutboxEmail

VERSION = 1


def enqueue(to, subject, text, lifetime):
    """Queue an email. The mailer gives up on it once `lifetime` has passed.

    The format is shared with the Go service in mailer/. Both sides test it against
    mailer/testdata/email.v1.json; a breaking change needs a new version.
    """
    email_id = uuid.uuid4()
    OutboxEmail.objects.create(id=email_id, message={
        'version': VERSION,
        'id': str(email_id),
        'to': to,
        'subject': subject,
        'text': text,
        'expires_at': (timezone.now() + lifetime).strftime('%Y-%m-%dT%H:%M:%SZ'),
    })
