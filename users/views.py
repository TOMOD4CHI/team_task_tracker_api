from django.contrib.auth import get_user_model
from rest_framework import generics, status
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import emails
from .serializers import (
    EmailSerializer,
    LoginSerializer,
    ProfileSerializer,
    RegisterSerializer,
    VerifyEmailSerializer,
)
from .throttles import EmailAddressThrottle, LoginRateThrottle

User = get_user_model()


class PublicAuthView(generics.GenericAPIView):
    """Base for the endpoints used before logging in."""

    # No authentication, so a stale token in the request can't cause a 401 here.
    authentication_classes = []
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self.respond(serializer)

    def profile(self, user):
        return ProfileSerializer(user, context=self.get_serializer_context()).data

    def token_response(self, user):
        token, _ = Token.objects.get_or_create(user=user)
        return Response({'token': token.key, 'user': self.profile(user)})


class RegisterView(PublicAuthView):
    serializer_class = RegisterSerializer
    throttle_scope = 'register'

    def respond(self, serializer):
        user = serializer.save()
        emails.send_verification(user)
        return Response({'user': self.profile(user)}, status=status.HTTP_201_CREATED)


class LoginView(PublicAuthView):
    serializer_class = LoginSerializer
    throttle_classes = [LoginRateThrottle]

    def respond(self, serializer):
        return self.token_response(serializer.validated_data['user'])


class VerifyEmailView(PublicAuthView):
    serializer_class = VerifyEmailSerializer
    throttle_classes = [LoginRateThrottle]

    def respond(self, serializer):
        user = serializer.validated_data['user']
        user.email_verified = True
        user.save(update_fields=['email_verified'])
        return self.token_response(user)


class EmailRequestView(PublicAuthView):
    """Answers the same whether or not the address has an account."""

    serializer_class = EmailSerializer
    throttle_classes = [ScopedRateThrottle, EmailAddressThrottle]
    throttle_scope = 'email'

    def respond(self, serializer):
        email = serializer.validated_data['email'].lower()
        user = User.objects.filter(email=email, is_active=True).first()
        if user:
            self.send(user)
        return Response(
            {'detail': 'If that address has an account that needs it, an email is on its way.'},
            status=status.HTTP_202_ACCEPTED,
        )


class ResendVerificationView(EmailRequestView):
    def send(self, user):
        if not user.email_verified:
            emails.send_verification(user)


class LogoutView(APIView):
    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = ProfileSerializer

    def get_object(self):
        return self.request.user
