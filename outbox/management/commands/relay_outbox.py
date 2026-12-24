import logging
import signal
import threading

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import DatabaseError, close_old_connections
from redis import Redis, RedisError

from outbox.relay import relay_batch

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = 'Hands queued emails to the mailer, until stopped.'

    def handle(self, *args, **options):
        if not settings.REDIS_URL:
            raise CommandError('Set REDIS_URL first.')
        redis = Redis.from_url(settings.REDIS_URL)
        stop = threading.Event()
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: stop.set())
        while not stop.is_set():
            try:
                pause = 0 if relay_batch(redis) else 1
            except (DatabaseError, RedisError) as error:
                # Nothing is lost: the emails stay in the outbox.
                logger.error('Could not relay emails, retrying: %s', error)
                close_old_connections()
                pause = 5
            stop.wait(pause)
