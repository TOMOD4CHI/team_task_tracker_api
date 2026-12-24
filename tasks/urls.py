from rest_framework.routers import SimpleRouter

from .views import CommentViewSet, TaskViewSet

router = SimpleRouter()
router.register(r'(?P<task_pk>\d+)/comments', CommentViewSet, basename='comment')
router.register('', TaskViewSet, basename='task')

urlpatterns = router.urls
