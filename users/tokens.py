from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import PasswordResetTokenGenerator
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode


class EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    key_salt = 'users.email-verification'

    def _make_hash_value(self, user, timestamp):
        # Verifying changes the hash, so a token only works once.
        return f'{super()._make_hash_value(user, timestamp)}{user.email_verified}'


email_verification = EmailVerificationTokenGenerator()
password_reset = PasswordResetTokenGenerator()  # stops working once the password changes


def make_token(user, generator):
    """One opaque string that identifies the user and proves access to their inbox."""
    return f'{urlsafe_base64_encode(force_bytes(user.pk))}.{generator.make_token(user)}'


def get_user(token, generator):
    """The active user a token was made for, or None if it is no longer valid."""
    User = get_user_model()
    try:
        encoded_pk, secret = token.split('.')
        user = User.objects.get(pk=int(urlsafe_base64_decode(encoded_pk)), is_active=True)
    except (ValueError, User.DoesNotExist):
        return None
    return user if generator.check_token(user, secret) else None
