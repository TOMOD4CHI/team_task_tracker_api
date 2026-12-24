from rest_framework.permissions import SAFE_METHODS, BasePermission


class IsProjectOwnerOrReadOnly(BasePermission):
    """Views must limit their queryset to the user's own projects."""

    def has_object_permission(self, request, view, obj):
        return request.method in SAFE_METHODS or obj.is_owner(request.user)
