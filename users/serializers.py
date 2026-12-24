from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from rest_framework import serializers

from mysite.serializers import PartialSaveSerializer

User = get_user_model()

MAX_PICTURE_BYTES = 5 * 1024 * 1024


class PublicUserSerializer(serializers.ModelSerializer):
    """What fellow project members may see about a user."""

    class Meta:
        model = User
        fields = ['id', 'username', 'profile_picture']
        read_only_fields = fields


class ProfileSerializer(PartialSaveSerializer):
    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'first_name', 'last_name', 'profile_picture']
        read_only_fields = ['email']

    def validate_profile_picture(self, picture):
        if picture and picture.size > MAX_PICTURE_BYTES:
            raise serializers.ValidationError('The picture must be 5 MB or smaller.')
        return picture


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
        return {'user': user}
