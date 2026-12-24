from django.shortcuts import get_object_or_404
from rest_framework import viewsets

from .models import Comment, Task
from .permissions import CommentPermission, OnlyProjectOwnerDeletes
from .serializers import CommentSerializer, TaskSerializer


class TaskViewSet(viewsets.ModelViewSet):
    serializer_class = TaskSerializer
    permission_classes = [*viewsets.ModelViewSet.permission_classes, OnlyProjectOwnerDeletes]

    def get_queryset(self):
        return (
            Task.objects.filter(project__members=self.request.user)
            .select_related('project')
            .order_by('-created_at', '-id')
        )


class CommentViewSet(viewsets.ModelViewSet):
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
        serializer.save(task=self.get_task(), author=self.request.user)
