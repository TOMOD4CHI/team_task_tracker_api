from django.db import DatabaseError, transaction
from rest_framework import serializers
from rest_framework.exceptions import NotFound


class PartialSaveSerializer(serializers.ModelSerializer):
    """Writes only the submitted fields, so overlapping edits don't undo each other."""

    def update(self, instance, validated_data):
        for name, value in validated_data.items():
            setattr(instance, name, value)
        timestamps = [f.name for f in instance._meta.fields if getattr(f, 'auto_now', False)]
        try:
            with transaction.atomic():
                instance.save(update_fields=[*validated_data, *timestamps])
            # Pick up what others changed, for the response and live updates.
            instance.refresh_from_db()
        except (DatabaseError, instance.DoesNotExist):
            if type(instance).objects.filter(pk=instance.pk).exists():
                raise
            raise NotFound()  # deleted since it was loaded
        return instance
