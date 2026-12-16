import logging

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Sum
from rest_framework import permissions, serializers, status, views
from rest_framework.authtoken.models import Token
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle

from apps.documents.models import Document
from apps.quizzes.models import QuizAttempt

logger = logging.getLogger(__name__)
User = get_user_model()


def build_profile(user):
    attempts = QuizAttempt.objects.filter(user=user)
    totals = attempts.aggregate(score=Sum('score'), possible=Sum('total_questions'))
    average = None
    if totals['possible']:
        average = round(totals['score'] / totals['possible'] * 100, 1)

    return {
        'username': user.username,
        'email': user.email,
        'date_joined': user.date_joined,
        'has_password': user.has_usable_password(),
        'stats': {
            'documents': Document.objects.filter(user=user).count(),
            'quizzes_taken': attempts.count(),
            'average_score': average,  # percentage across all attempts, None if no attempts yet
        },
    }


class UsernameUpdateSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ['username']

    def validate_username(self, value):
        value = value.strip()
        taken = User.objects.filter(username__iexact=value).exclude(pk=self.instance.pk)
        if taken.exists():
            raise serializers.ValidationError('A user with that username already exists.')
        return value


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    new_password1 = serializers.CharField(write_only=True)
    new_password2 = serializers.CharField(write_only=True)

    def validate(self, attrs):
        user = self.context['user']

        if not user.has_usable_password():
            raise serializers.ValidationError(
                {'old_password': 'This account has no password. Use "Forgot password" to set one.'}
            )
        if not user.check_password(attrs['old_password']):
            raise serializers.ValidationError({'old_password': 'Your current password is incorrect.'})
        if attrs['new_password1'] != attrs['new_password2']:
            raise serializers.ValidationError({'new_password2': 'Passwords do not match.'})
        if attrs['new_password1'] == attrs['old_password']:
            raise serializers.ValidationError(
                {'new_password1': 'The new password must be different from the current one.'}
            )
        try:
            validate_password(attrs['new_password1'], user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({'new_password1': list(exc.messages)})
        return attrs


class DeleteAccountSerializer(serializers.Serializer):
    confirmation = serializers.CharField()
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)

    def validate(self, attrs):
        user = self.context['user']

        if attrs['confirmation'] != 'DELETE':
            raise serializers.ValidationError({'confirmation': 'Type DELETE to confirm.'})
        if user.has_usable_password() and not user.check_password(attrs.get('password', '')):
            raise serializers.ValidationError({'password': 'Your password is incorrect.'})
        return attrs


class ProfileView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'profile_sensitive'

    def get_throttles(self):
        # Only the destructive DELETE is rate limited, reading and editing are not
        if self.request.method == 'DELETE':
            return super().get_throttles()
        return []

    def get(self, request):
        return Response(build_profile(request.user))

    def patch(self, request):
        serializer = UsernameUpdateSerializer(request.user, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(build_profile(request.user))

    def delete(self, request):
        serializer = DeleteAccountSerializer(data=request.data, context={'user': request.user})
        serializer.is_valid(raise_exception=True)

        user = request.user
        with transaction.atomic():
            # Uploaded PDFs live on disk or object storage, so remove them explicitly
            for document in Document.objects.filter(user=user):
                if document.file:
                    try:
                        document.file.delete(save=False)
                    except Exception:
                        logger.exception('Could not delete file for document %s', document.pk)
            user.delete()

        return Response(status=status.HTTP_204_NO_CONTENT)


class ChangePasswordView(views.APIView):
    permission_classes = [permissions.IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'profile_sensitive'

    def post(self, request):
        serializer = ChangePasswordSerializer(data=request.data, context={'user': request.user})
        serializer.is_valid(raise_exception=True)

        user = request.user
        user.set_password(serializer.validated_data['new_password1'])
        user.save()

        # Rotate the API token so any old token stops working
        Token.objects.filter(user=user).delete()
        token = Token.objects.create(user=user)

        return Response({'detail': 'Your password has been changed.', 'key': token.key})