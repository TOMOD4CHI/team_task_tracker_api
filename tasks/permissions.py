from rest_framework.permissions import SAFE_METHODS, BasePermission

# Both classes rely on the view limiting its queryset to the user's own projects.


class OnlyProjectOwnerDeletes(BasePermission):
    def has_object_permission(self, request, view, task):
        return request.method != 'DELETE' or task.project.is_owner(request.user)


class CommentPermission(BasePermission):
    """Authors edit and delete their comments; project owners may delete any."""

    def has_object_permission(self, request, view, comment):
        if request.method in SAFE_METHODS or comment.author_id == request.user.pk:
            return True
        return request.method == 'DELETE' and comment.task.project.is_owner(request.user)
