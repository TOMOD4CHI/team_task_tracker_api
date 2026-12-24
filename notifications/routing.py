from django.urls import path

from .consumers import ProjectConsumer

websocket_urlpatterns = [
    path('ws/projects/<int:project_pk>/', ProjectConsumer.as_asgi()),
]
