from django.shortcuts import get_object_or_404
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import viewsets
from rest_framework.filters import SearchFilter

from idempotency.mixins import IdempotentCreateMixin
from mysite.filters import StableOrderingFilter
from notifications.events import broadcast

from .filters import TaskFilter
from .models import Comment, Task
from .permissions import CommentPermission, OnlyProjectOwnerDeletes
from .serializers import CommentSerializer, TaskSerializer


class TaskViewSet(IdempotentCreateMixin, viewsets.ModelViewSet):
    serializer_class = TaskSerializer
    permission_classes = [*viewsets.ModelViewSet.permission_classes, OnlyProjectOwnerDeletes]
    filter_backends = [DjangoFilterBackend, SearchFilter, StableOrderingFilter]
    filterset_class = TaskFilter
    search_fields = ['title', 'description']
    ordering_fields = ['title', 'completed', 'created_at', 'updated_at']

    def get_queryset(self):
        return Task.objects.filter(project__members=self.request.user).order_by('-created_at', '-id')

    def perform_create(self, serializer):
        task = serializer.save()
        broadcast(task.project_id, 'task.created', serializer.data)

    def perform_update(self, serializer):
        task = serializer.save()
        broadcast(task.project_id, 'task.updated', serializer.data)

    def perform_destroy(self, task):
        task_id = task.pk
        task.delete()
        broadcast(task.project_id, 'task.deleted', {'id': task_id})


class CommentViewSet(IdempotentCreateMixin, viewsets.ModelViewSet):
    serializer_class = CommentSerializer
    permission_classes = [*viewsets.ModelViewSet.permission_classes, CommentPermission]

    def get_task(self):
        tasks = Task.objects.filter(project__members=self.request.user)
        return get_object_or_404(tasks, pk=self.kwargs['task_pk'])

    def get_queryset(self):
        return (
            Comment.objects.filter(task=self.get_task())
            .select_related('author', 'task__project')
            .order_by('created_at', 'id')
        )

    def perform_create(self, serializer):
        comment = serializer.save(task=self.get_task(), author=self.request.user)
        self.broadcast('comment.created', comment, serializer.data)

    def perform_update(self, serializer):
        comment = serializer.save()
        self.broadcast('comment.updated', comment, serializer.data)

    def perform_destroy(self, comment):
        comment_id = comment.pk
        comment.delete()
        self.broadcast('comment.deleted', comment, {'id': comment_id})

    def broadcast(self, event, comment, data):
        # The REST URL names the task; an event has to carry it.
        broadcast(comment.task.project_id, event, {**data, 'task': comment.task_id})
