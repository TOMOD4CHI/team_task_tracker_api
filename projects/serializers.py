from django.contrib.auth import get_user_model
from rest_framework import serializers

from mysite.serializers import PartialSaveSerializer
from users.serializers import PublicUserSerializer

from .models import Membership, Project

User = get_user_model()


class ProjectSerializer(PartialSaveSerializer):
    class Meta:
        model = Project
        fields = ['id', 'title', 'description', 'created_at', 'updated_at']


class MembershipSerializer(serializers.ModelSerializer):
    user = PublicUserSerializer(read_only=True)

    class Meta:
        model = Membership
        fields = ['user', 'role']


class AddMemberSerializer(serializers.Serializer):
    email = serializers.EmailField()
    role = serializers.ChoiceField(choices=Membership.Role.choices, default=Membership.Role.MEMBER)

    def validate_email(self, value):
        self.user = User.objects.filter(
            email=value.lower(), email_verified=True, is_active=True,
        ).first()
        if self.user is None:
            raise serializers.ValidationError('No user with that verified email.')
        return value

    def create(self, validated_data):
        membership, created = Membership.objects.get_or_create(
            user=self.user,
            project=validated_data['project'],
            defaults={'role': validated_data['role']},
        )
        if not created:
            raise serializers.ValidationError({'email': ['This user is already a member.']})
        return membership
