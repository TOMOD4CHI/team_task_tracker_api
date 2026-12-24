import uuid

from django.db import models


class OutboxEmail(models.Model):
    """An email waiting for relay_outbox to hand it to the mailer.

    Saved in the same transaction as whatever caused it, so neither exists without
    the other. Deleted once handed over, because the text can contain a token.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    message = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    def __str__(self):
        return str(self.id)
