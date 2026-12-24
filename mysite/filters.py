from rest_framework.filters import OrderingFilter


class StableOrderingFilter(OrderingFilter):
    """Breaks ties by newest id, so equal rows can't repeat or vanish between pages."""

    def get_ordering(self, request, queryset, view):
        ordering = super().get_ordering(request, queryset, view)
        return [*ordering, '-id'] if ordering else ordering
