import hashlib
from functools import cache

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.conf import settings
from django.db import transaction
from redis import Redis
from rest_framework.authtoken.models import Token
from rest_framework.renderers import JSONRenderer

VERSION = 1
CHANNEL = 'live-updates'


def project_group(project_id):
    return f'project.{project_id}'


def broadcast(project_id, event, data):
    """Tell everyone connected to the project about a change, once it is committed."""
    message = {'event': event, 'data': data}
    send = send_to_service if settings.LIVE_SERVICE else send_to_channels
    # robust: the change is already saved, so broken messaging is logged instead of
    # failing the request.
    transaction.on_commit(lambda: send(project_id, message), robust=True)


def send_to_channels(project_id, message):
    text = JSONRenderer().render(message).decode()
    async_to_sync(get_channel_layer().group_send)(
        project_group(project_id), {'type': 'project.event', 'text': text},
    )


def send_to_service(project_id, message):
    """Publish to the Go service in live/, naming who may read it.

    The format is shared: both sides test it against live/testdata/event.v1.json, and
    a breaking change needs a new version. Tokens are hashed because the service only
    has to recognise them.
    """
    tokens = Token.objects.filter(
        user__is_active=True, user__membership__project=project_id,
    ).values_list('key', flat=True)
    redis_client().publish(CHANNEL, JSONRenderer().render({
        'version': VERSION,
        'project': project_id,
        'readers': [hashlib.sha256(token.encode()).hexdigest() for token in tokens],
        'event': message,
    }))


@cache
def redis_client():
    return Redis.from_url(settings.REDIS_URL, socket_timeout=5, socket_connect_timeout=5)
