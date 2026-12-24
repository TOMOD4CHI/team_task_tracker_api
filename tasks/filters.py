import django_filters
from django import forms
from django.db.models import BigIntegerField

from .models import Task


class IdFilter(django_filters.NumberFilter):
    """Rejects numbers that can't be an id, which the database would choke on."""

    field_class = forms.IntegerField

    def __init__(self, **kwargs):
        super().__init__(min_value=0, max_value=BigIntegerField.MAX_BIGINT, **kwargs)


class TaskFilter(django_filters.FilterSet):
    # Plain numbers rather than the default model choices: those answer "invalid
    # choice" only for missing ids, which would reveal that a project exists.
    project = IdFilter()
    responsible = IdFilter()

    class Meta:
        model = Task
        fields = ['project', 'responsible', 'completed']
