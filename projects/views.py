from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status, viewsets
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.filters import SearchFilter
from rest_framework.response import Response

from idempotency.mixins import IdempotentCreateMixin
from mysite.filters import StableOrderingFilter

from .models import Membership, Project
from .permissions import IsProjectOwnerOrReadOnly
from .serializers import AddMemberSerializer, MembershipSerializer, ProjectSerializer


class ProjectViewSet(IdempotentCreateMixin, viewsets.ModelViewSet):
    serializer_class = ProjectSerializer
    permission_classes = [*viewsets.ModelViewSet.permission_classes, IsProjectOwnerOrReadOnly]
    filter_backends = [SearchFilter, StableOrderingFilter]
    search_fields = ['title', 'description']
    ordering_fields = ['title', 'created_at', 'updated_at']

    def get_queryset(self):
        return Project.objects.filter(members=self.request.user).order_by('-created_at', '-id')

    @transaction.atomic
    def perform_create(self, serializer):
        project = serializer.save()
        Membership.objects.create(
            user=self.request.user, project=project, role=Membership.Role.OWNER,
        )


class MembershipViewSet(viewsets.GenericViewSet):
    """Members of one project, addressed by user id."""

    serializer_class = MembershipSerializer

    def get_serializer_class(self):
        return AddMemberSerializer if self.action == 'create' else MembershipSerializer

    def get_project(self, *, lock=False):
        projects = Project.objects.filter(members=self.request.user)
        if lock:
            projects = projects.select_for_update()
        return get_object_or_404(projects, pk=self.kwargs['project_pk'])

    def get_queryset(self):
        return self.get_project().membership_set.select_related('user').order_by('id')

    def require_owner(self, project):
        if not project.is_owner(self.request.user):
            raise PermissionDenied('Only project owners can manage members.')

    def require_another_owner(self, membership):
        others = Membership.objects.filter(
            project=membership.project_id, role=Membership.Role.OWNER,
        ).exclude(pk=membership.pk)
        if membership.role == Membership.Role.OWNER and not others.exists():
            raise ValidationError('A project must keep at least one owner.')

    def list(self, request, project_pk):
        serializer = self.get_serializer(self.paginate_queryset(self.get_queryset()), many=True)
        return self.get_paginated_response(serializer.data)

    def create(self, request, project_pk):
        project = self.get_project()
        self.require_owner(project)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = serializer.save(project=project)
        data = MembershipSerializer(membership, context=self.get_serializer_context()).data
        return Response(data, status=status.HTTP_201_CREATED)

    # The project row is locked below so that two owners leaving or stepping
    # down at the same time can't leave the project without an owner.

    @transaction.atomic
    def partial_update(self, request, project_pk, user_pk):
        project = self.get_project(lock=True)
        self.require_owner(project)
        membership = get_object_or_404(project.membership_set, user=user_pk)
        serializer = self.get_serializer(membership, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data.get('role', membership.role) != Membership.Role.OWNER:
            self.require_another_owner(membership)
        serializer.save()
        return Response(serializer.data)

    @transaction.atomic
    def destroy(self, request, project_pk, user_pk):
        project = self.get_project(lock=True)
        if user_pk != request.user.pk:  # anyone may leave
            self.require_owner(project)
        membership = get_object_or_404(project.membership_set, user=user_pk)
        self.require_another_owner(membership)
        membership.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
