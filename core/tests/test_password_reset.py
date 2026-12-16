import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.cache import cache
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework.test import APIClient

User = get_user_model()

RESET_URL = '/api/auth/password/reset/'
CONFIRM_URL = '/api/auth/password/reset/confirm/'
GENERIC = "If an account with that email exists, a password reset link has been sent."
NEW_PASSWORD = 'Brand#NewPass2026'


@pytest.fixture(autouse=True)
def clear_throttle_cache():
    # The reset endpoints are rate limited, so reset the counters between tests
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def client():
    return APIClient()


@pytest.fixture
def user(db):
    return User.objects.create_user(
        username='sam', email='sam@example.com', password='OldPass#12345'
    )


def reset_params(user):
    return {
        'uid': urlsafe_base64_encode(force_bytes(user.pk)),
        'token': default_token_generator.make_token(user),
    }


def confirm_payload(user, **overrides):
    payload = {
        **reset_params(user),
        'new_password1': NEW_PASSWORD,
        'new_password2': NEW_PASSWORD,
    }
    payload.update(overrides)
    return payload


# ---------- Requesting a reset ----------

def test_request_sends_email_with_frontend_link(client, user, mailoutbox):
    response = client.post(RESET_URL, {'email': 'sam@example.com'}, format='json')

    assert response.status_code == 200
    assert response.data['detail'] == GENERIC
    assert len(mailoutbox) == 1
    assert mailoutbox[0].to == ['sam@example.com']
    assert f"{settings.FRONTEND_URL}/reset-password/" in mailoutbox[0].body


def test_request_email_match_is_case_insensitive(client, user, mailoutbox):
    response = client.post(RESET_URL, {'email': 'SAM@Example.com'}, format='json')

    assert response.status_code == 200
    assert len(mailoutbox) == 1


def test_request_unknown_email_gives_same_response_and_sends_nothing(client, db, mailoutbox):
    response = client.post(RESET_URL, {'email': 'nobody@example.com'}, format='json')

    assert response.status_code == 200
    assert response.data['detail'] == GENERIC
    assert len(mailoutbox) == 0


def test_request_inactive_user_gets_no_email(client, user, mailoutbox):
    user.is_active = False
    user.save()

    response = client.post(RESET_URL, {'email': 'sam@example.com'}, format='json')

    assert response.status_code == 200
    assert len(mailoutbox) == 0


@pytest.mark.parametrize('payload', [{}, {'email': ''}, {'email': 'not-an-email'}])
def test_request_rejects_missing_or_invalid_email(client, db, payload):
    response = client.post(RESET_URL, payload, format='json')

    assert response.status_code == 400
    assert 'email' in response.data


def test_request_is_rate_limited(client, user):
    for _ in range(5):
        assert client.post(RESET_URL, {'email': 'sam@example.com'}, format='json').status_code == 200

    response = client.post(RESET_URL, {'email': 'sam@example.com'}, format='json')

    assert response.status_code == 429


# ---------- Confirming a reset ----------

def test_confirm_resets_password(client, user):
    response = client.post(CONFIRM_URL, confirm_payload(user), format='json')

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)
    assert not user.check_password('OldPass#12345')


def test_confirm_token_cannot_be_reused(client, user):
    payload = confirm_payload(user)
    assert client.post(CONFIRM_URL, payload, format='json').status_code == 200

    second = client.post(CONFIRM_URL, payload, format='json')

    assert second.status_code == 400
    assert 'token' in second.data


def test_confirm_rejects_invalid_token(client, user):
    response = client.post(CONFIRM_URL, confirm_payload(user, token='bad-token'), format='json')

    assert response.status_code == 400
    assert 'token' in response.data
    user.refresh_from_db()
    assert user.check_password('OldPass#12345')


def test_confirm_rejects_invalid_uid(client, user):
    response = client.post(CONFIRM_URL, confirm_payload(user, uid='not-a-uid'), format='json')

    assert response.status_code == 400
    assert 'token' in response.data


def test_confirm_rejects_mismatched_passwords(client, user):
    response = client.post(
        CONFIRM_URL, confirm_payload(user, new_password2='Different#Pass2026'), format='json'
    )

    assert response.status_code == 400
    assert 'new_password2' in response.data
    user.refresh_from_db()
    assert user.check_password('OldPass#12345')


@pytest.mark.parametrize('weak', ['password123', '12345678', 'short1!'])
def test_confirm_rejects_weak_passwords(client, user, weak):
    response = client.post(
        CONFIRM_URL, confirm_payload(user, new_password1=weak, new_password2=weak), format='json'
    )

    assert response.status_code == 400
    assert 'new_password1' in response.data
    user.refresh_from_db()
    assert user.check_password('OldPass#12345')


def test_confirm_rejects_missing_fields(client, db):
    response = client.post(CONFIRM_URL, {}, format='json')

    assert response.status_code == 400