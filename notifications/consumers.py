from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings
from rest_framework.authtoken.models import Token

from .events import project_group

ACCESS_LOST = 4403


class ProjectConsumer(AsyncWebsocketConsumer):
    """Streams one project's events to a member; incoming messages are ignored.

    Browsers can't set headers on a WebSocket, and tokens in URLs end up in logs,
    so the token arrives as a subprotocol: new WebSocket(url, ['token', token]).
    """

    token = None
    group = None

    async def connect(self):
        match self.scope['subprotocols']:
            case ['token', token]:
                self.token = token
        # With the Go service, no events arrive here.
        if settings.LIVE_SERVICE or not await self.has_access():
            await self.close()
            return
        self.group = project_group(self.scope['url_route']['kwargs']['project_pk'])
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept(subprotocol='token')

    async def disconnect(self, code):
        if self.group:
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def project_event(self, event):
        # Checked per event: the user may have logged out or been removed since.
        if await self.has_access():
            await self.send(text_data=event['text'])
        else:
            await self.close(ACCESS_LOST)

    @database_sync_to_async
    def has_access(self):
        return self.token is not None and Token.objects.filter(
            key=self.token,
            user__is_active=True,
            user__membership__project=self.scope['url_route']['kwargs']['project_pk'],
        ).exists()
