import django_filters

from .models import Task


class TaskFilter(django_filters.FilterSet):
    # Plain numbers rather than the default model choices: those answer "invalid
    # choice" only for missing ids, which would reveal that a project exists.
    project = django_filters.NumberFilter()
    responsible = django_filters.NumberFilter()

    class Meta:
        model = Task
        fields = ['project', 'responsible', 'completed']
