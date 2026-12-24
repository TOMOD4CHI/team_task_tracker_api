from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from rest_framework.renderers import JSONRenderer


def project_group(project_id):
    return f'project.{project_id}'


def broadcast(project_id, event, data):
    """Tell everyone connected to the project about a change, once it is committed."""
    text = JSONRenderer().render({'event': event, 'data': data}).decode()

    def send():
        async_to_sync(get_channel_layer().group_send)(
            project_group(project_id), {'type': 'project.event', 'text': text},
        )

    # robust: the change is already saved, so a broken channel layer is logged
    # instead of failing the request.
    transaction.on_commit(send, robust=True)
