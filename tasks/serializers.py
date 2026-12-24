from django.contrib.auth import get_user_model
from django.db.models import Q
from rest_framework import serializers

from mysite.serializers import PartialSaveSerializer
from projects.models import Membership, Project
from users.serializers import PublicUserSerializer

from .models import Comment, Task

User = get_user_model()


class TaskSerializer(PartialSaveSerializer):
    class Meta:
        model = Task
        fields = [
            'id', 'title', 'description', 'project', 'responsible',
            'completed', 'created_at', 'updated_at',
        ]

    def get_fields(self):
        fields = super().get_fields()
        # Anything outside the user's own projects is reported as non-existent, and
        # stays out of the browsable API's dropdowns.
        user = self.context['request'].user
        fields['project'].queryset = Project.objects.filter(members=user)
        visible = Q(pk__in=Membership.objects.filter(project__members=user).values('user'))
        if isinstance(self.instance, Task):
            visible |= Q(pk=self.instance.responsible_id)  # may have left the project
        fields['responsible'].queryset = User.objects.filter(visible)
        return fields

    def validate_project(self, project):
        if self.instance and project != self.instance.project:
            raise serializers.ValidationError('A task cannot be moved to another project.')
        return project

    def validate(self, attrs):
        responsible = attrs.get('responsible')
        # An unchanged assignee is fine even if they have since left the project.
        changed = responsible and not (
            self.instance and responsible.pk == self.instance.responsible_id
        )
        project = attrs.get('project') or self.instance.project
        if changed and not project.members.filter(pk=responsible.pk).exists():
            raise serializers.ValidationError(
                {'responsible': ['The responsible user must be a member of the project.']},
            )
        return attrs


class CommentSerializer(PartialSaveSerializer):
    author = PublicUserSerializer(read_only=True)

    class Meta:
        model = Comment
        fields = ['id', 'author', 'content', 'created_at', 'updated_at']
