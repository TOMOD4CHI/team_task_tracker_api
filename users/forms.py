from django.contrib.admin.forms import AdminAuthenticationForm
from django.core.exceptions import ValidationError

from .throttles import LoginRateThrottle


class ThrottledAdminLoginForm(AdminAuthenticationForm):
    def clean(self):
        # Before the password check, so a refused attempt reveals nothing.
        if not LoginRateThrottle().allow_request(self.request, view=None):
            raise ValidationError('Too many login attempts. Try again in a minute.')
        return super().clean()
