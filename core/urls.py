"""
URL configuration for core project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from rest_framework.authtoken.views import obtain_auth_token
from apps.documents.views import CurrentUserTokenView
from dj_rest_auth.views import LogoutView
from dj_rest_auth.registration.views import VerifyEmailView
from core.views import NoCsrfRegisterView, NoCsrfLoginView
from core.views import health
from core.password_reset import PasswordResetRequestView, PasswordResetConfirmView
from core.profile import ProfileView, ChangePasswordView

urlpatterns = [
    path('admin/', admin.site.urls),
    path('accounts/', include('allauth.urls')),
    path('api/auth/register/', NoCsrfRegisterView.as_view(), name='rest_register'),
    path('api/health/', health, name='health'),
    path('api/auth/password/reset/', PasswordResetRequestView.as_view(), name='api_password_reset'),
    path('api/auth/password/reset/confirm/', PasswordResetConfirmView.as_view(), name='api_password_reset_confirm'),
    path('api/auth/login/', NoCsrfLoginView.as_view(), name='rest_login'),
    path('api/auth/logout/', LogoutView.as_view(), name='rest_logout'),
    path('api/auth/registration/account-confirm-email/', VerifyEmailView.as_view(), name='account_confirm_email'),
    path('api/', include('apps.documents.urls')),
    path('api/', include('apps.quizzes.urls')),
    path('api/', include('apps.summarization.urls')),
    path('api/', include('apps.analytics.urls')),
    path('api/', include('apps.rag_chat.urls')),
    path('api/token/', obtain_auth_token),
    path('api/auth/token/', CurrentUserTokenView.as_view(), name='current-user-token'),
    path('api/profile/', ProfileView.as_view(), name='profile'),
    path('api/profile/change-password/', ChangePasswordView.as_view(), name='profile_change_password'),
]