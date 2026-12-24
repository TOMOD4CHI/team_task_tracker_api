import json

from django.db import connection, transaction

from .models import OutboxEmail

STREAM = 'emails'


def relay_batch(redis, size=100):
    """Move the oldest emails to the Redis stream, and return how many.

    A crash before the commit relays them again. The mailer recognises those by id.
    """
    with transaction.atomic():
        emails = list(
            OutboxEmail.objects.select_for_update(
                skip_locked=connection.features.has_select_for_update_skip_locked,
            ).order_by('created_at')[:size]
        )
        for email in emails:
            redis.xadd(STREAM, {'message': json.dumps(email.message)})
        OutboxEmail.objects.filter(pk__in=[email.pk for email in emails]).delete()
    return len(emails)
