from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers

from mysite.serializers import PartialSaveSerializer

from . import tokens
from .fields import ProfilePictureField

User = get_user_model()


class PublicUserSerializer(serializers.ModelSerializer):
    """What fellow project members may see about a user."""

    class Meta:
        model = User
        fields = ['id', 'username', 'profile_picture']
        read_only_fields = fields


class ProfileSerializer(PartialSaveSerializer):
    profile_picture = ProfilePictureField(required=False, allow_null=True)

    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'first_name', 'last_name', 'profile_picture']
        read_only_fields = ['email']


def check_password_strength(password, user, field):
    try:
        validate_password(password, user)
    except DjangoValidationError as error:
        raise serializers.ValidationError({field: error.messages})


class RegisterSerializer(serializers.ModelSerializer):
    password = serializers.CharField(write_only=True, trim_whitespace=False)

    class Meta:
        model = User
        fields = ['username', 'email', 'password', 'first_name', 'last_name']

    def validate_email(self, value):
        value = value.lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError('A user with that email already exists.')
        return value

    def validate(self, attrs):
        # Checked here rather than per field: similarity needs the whole user.
        user = User(**{k: v for k, v in attrs.items() if k != 'password'})
        check_password_strength(attrs['password'], user, 'password')
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        return User.objects.create_user(**validated_data)


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(trim_whitespace=False)

    def validate(self, attrs):
        user = authenticate(
            self.context['request'], username=attrs['email'].lower(), password=attrs['password'],
        )
        if user is None:
            raise serializers.ValidationError('Unable to log in with the provided credentials.')
        # Only said to someone who knows the password.
        if not user.email_verified:
            raise serializers.ValidationError(
                'Verify your email before logging in.', code='email_not_verified',
            )
        return {'user': user}


class EmailSerializer(serializers.Serializer):
    email = serializers.EmailField()


class TokenSerializer(serializers.Serializer):
    """Base for actions that need a token we sent by email."""

    generator = None
    token = serializers.CharField()

    def validate(self, attrs):
        attrs['user'] = tokens.get_user(attrs['token'], self.generator)
        if attrs['user'] is None:
            raise serializers.ValidationError({'token': ['This token is invalid or has expired.']})
        return attrs


class VerifyEmailSerializer(TokenSerializer):
    """Needs the password too.

    Otherwise, when an impostor registers someone's address, that person following
    the link would activate an account the impostor can log in to.
    """

    generator = tokens.email_verification
    password = serializers.CharField(trim_whitespace=False)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if not attrs['user'].check_password(attrs['password']):
            raise serializers.ValidationError({'password': ['Wrong password.']})
        return attrs


class ResetPasswordSerializer(TokenSerializer):
    generator = tokens.password_reset
    new_password = serializers.CharField(trim_whitespace=False)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        check_password_strength(attrs['new_password'], attrs['user'], 'new_password')
        return attrs


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(trim_whitespace=False)
    new_password = serializers.CharField(trim_whitespace=False)

    def validate_current_password(self, value):
        if not self.context['request'].user.check_password(value):
            raise serializers.ValidationError('Wrong password.')
        return value

    def validate(self, attrs):
        check_password_strength(attrs['new_password'], self.context['request'].user, 'new_password')
        return attrs
