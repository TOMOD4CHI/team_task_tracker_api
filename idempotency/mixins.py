import hashlib
import json
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.response import Response

from .models import IdempotencyKey

KEY_LIFETIME = timedelta(hours=24)


class KeyReused(APIException):
    status_code = status.HTTP_422_UNPROCESSABLE_ENTITY
    default_detail = 'This Idempotency-Key was already used for a different request.'
    default_code = 'idempotency_key_reused'


class IdempotentCreateMixin:
    """Lets clients retry a create safely by sending an Idempotency-Key header."""

    def create(self, request, *args, **kwargs):
        key = request.headers.get('Idempotency-Key')
        if not key:
            return super().create(request, *args, **kwargs)
        if len(key) > IdempotencyKey._meta.get_field('key').max_length:
            raise ValidationError({'Idempotency-Key': ['The key is too long.']})

        payload = json.dumps([request.path, request.data], sort_keys=True, default=str)
        fingerprint = hashlib.sha256(payload.encode()).hexdigest()

        # One transaction, so the key is only kept if the create succeeds, and a
        # simultaneous retry waits on the unique key until the outcome is known.
        with transaction.atomic():
            IdempotencyKey.objects.filter(
                user=request.user, created_at__lt=timezone.now() - KEY_LIFETIME,
            ).delete()
            try:
                with transaction.atomic():
                    record = IdempotencyKey.objects.create(
                        user=request.user, key=key, fingerprint=fingerprint,
                    )
            except IntegrityError:
                return self.replay(request, key, fingerprint)
            response = super().create(request, *args, **kwargs)
            record.object_id = response.data['id']
            record.save(update_fields=['object_id'])
            return response

    def replay(self, request, key, fingerprint):
        record = IdempotencyKey.objects.get(user=request.user, key=key)
        if record.fingerprint != fingerprint:
            raise KeyReused()
        # Read through the view's queryset: a 404 if it was deleted since, or
        # if the user has lost access.
        instance = get_object_or_404(self.get_queryset(), pk=record.object_id)
        return Response(
            self.get_serializer(instance).data,
            status=status.HTTP_201_CREATED,
            headers={'Idempotency-Replayed': 'true'},
        )
