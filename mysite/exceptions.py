import logging

from django.db import IntegrityError
from rest_framework import status, views
from rest_framework.exceptions import APIException

logger = logging.getLogger(__name__)


class Conflict(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = 'This conflicts with another change made at the same time.'
    default_code = 'conflict'


def exception_handler(exc, context):
    # Validation passed, yet the database refused: a simultaneous request got
    # there first. Logged, because a bug could also cause it.
    if isinstance(exc, IntegrityError):
        logger.warning('Request conflicted with the database', exc_info=exc)
        exc = Conflict()
    return views.exception_handler(exc, context)
