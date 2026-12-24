from rest_framework import generics, status
from rest_framework.authtoken.models import Token
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from .serializers import LoginSerializer, ProfileSerializer, RegisterSerializer
from .throttles import LoginRateThrottle


class TokenIssuingView(generics.GenericAPIView):
    """Base for the public endpoints that answer with a user and their token."""

    # No authentication, so a stale token in the request can't cause a 401 here.
    authentication_classes = []
    permission_classes = [AllowAny]

    def token_response(self, user, status_code):
        token, _ = Token.objects.get_or_create(user=user)
        profile = ProfileSerializer(user, context=self.get_serializer_context())
        return Response({'token': token.key, 'user': profile.data}, status=status_code)


class RegisterView(TokenIssuingView):
    serializer_class = RegisterSerializer
    throttle_scope = 'register'

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self.token_response(serializer.save(), status.HTTP_201_CREATED)


class LoginView(TokenIssuingView):
    serializer_class = LoginSerializer
    throttle_classes = [LoginRateThrottle]

    def post(self, request):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return self.token_response(serializer.validated_data['user'], status.HTTP_200_OK)


class LogoutView(APIView):
    def post(self, request):
        Token.objects.filter(user=request.user).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = ProfileSerializer

    def get_object(self):
        return self.request.user
