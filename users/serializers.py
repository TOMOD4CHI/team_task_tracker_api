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
        try:
            validate_password(attrs['password'], user)
        except DjangoValidationError as error:
            raise serializers.ValidationError({'password': error.messages})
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


class VerifyEmailSerializer(serializers.Serializer):
    """Needs the password too.

    Otherwise, when an impostor registers someone's address, that person following
    the link would activate an account the impostor can log in to.
    """

    token = serializers.CharField()
    password = serializers.CharField(trim_whitespace=False)

    def validate(self, attrs):
        user = tokens.get_user(attrs['token'], tokens.email_verification)
        if user is None:
            raise serializers.ValidationError({'token': ['This token is invalid or has expired.']})
        if not user.check_password(attrs['password']):
            raise serializers.ValidationError({'password': ['Wrong password.']})
        return {'user': user}
