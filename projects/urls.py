from django.urls import path
from rest_framework.routers import SimpleRouter

from .views import MembershipViewSet, ProjectViewSet

router = SimpleRouter()
router.register('', ProjectViewSet, basename='project')

urlpatterns = [
    path(
        '<int:project_pk>/members/',
        MembershipViewSet.as_view({'get': 'list', 'post': 'create'}),
        name='member-list',
    ),
    path(
        '<int:project_pk>/members/<int:user_pk>/',
        MembershipViewSet.as_view({'patch': 'partial_update', 'delete': 'destroy'}),
        name='member-detail',
    ),
    *router.urls,
]
