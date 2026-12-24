from django.urls import path

from . import views

urlpatterns = [
    path('register/', views.RegisterView.as_view(), name='register'),
    path('verify-email/', views.VerifyEmailView.as_view(), name='verify-email'),
    path('verify-email/resend/', views.ResendVerificationView.as_view(), name='resend-verification'),
    path('password/reset/', views.RequestPasswordResetView.as_view(), name='request-password-reset'),
    path('password/reset/confirm/', views.ResetPasswordView.as_view(), name='reset-password'),
    path('password/change/', views.ChangePasswordView.as_view(), name='change-password'),
    path('login/', views.LoginView.as_view(), name='login'),
    path('logout/', views.LogoutView.as_view(), name='logout'),
    path('me/', views.MeView.as_view(), name='me'),
]
