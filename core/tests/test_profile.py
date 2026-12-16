import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from rest_framework.authtoken.models import Token
from rest_framework.test import APIClient

from apps.documents.models import Document
from apps.quizzes.models import Quiz, QuizAttempt

User = get_user_model()

PROFILE_URL = '/api/profile/'
PASSWORD_URL = '/api/profile/change-password/'
OLD_PASSWORD = 'OldPass#12345'
NEW_PASSWORD = 'Brand#NewPass2026'


@pytest.fixture(autouse=True)
def clear_throttle_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def user(db):
    return User.objects.create_user(username='sam', email='sam@example.com', password=OLD_PASSWORD)


@pytest.fixture
def client(user):
    api = APIClient()
    api.force_authenticate(user=user)
    return api


def add_attempt(user, document, score, total):
    quiz = Quiz.objects.create(document=document, title='Quiz')
    return QuizAttempt.objects.create(user=user, quiz=quiz, score=score, total_questions=total)


# ---------- View profile ----------

def test_profile_requires_authentication(db):
    assert APIClient().get(PROFILE_URL).status_code == 401


def test_profile_returns_user_info(client):
    response = client.get(PROFILE_URL)

    assert response.status_code == 200
    assert response.data['username'] == 'sam'
    assert response.data['email'] == 'sam@example.com'
    assert response.data['has_password'] is True
    assert 'date_joined' in response.data


def test_profile_stats_are_zero_for_a_new_user(client):
    stats = client.get(PROFILE_URL).data['stats']

    assert stats == {'documents': 0, 'quizzes_taken': 0, 'average_score': None}


def test_profile_stats_count_only_the_current_users_data(client, user):
    other = User.objects.create_user(username='other', email='o@example.com', password=OLD_PASSWORD)
    mine = Document.objects.create(user=user, title='Mine')
    theirs = Document.objects.create(user=other, title='Theirs')
    add_attempt(user, mine, 4, 5)
    add_attempt(user, mine, 1, 5)
    add_attempt(other, theirs, 5, 5)

    stats = client.get(PROFILE_URL).data['stats']

    assert stats['documents'] == 1
    assert stats['quizzes_taken'] == 2
    assert stats['average_score'] == 50.0  # (4 + 1) / (5 + 5)


def test_profile_reports_no_password_for_google_style_accounts(client, user):
    user.set_unusable_password()
    user.save()

    assert client.get(PROFILE_URL).data['has_password'] is False


# ---------- Edit profile ----------

def test_update_username(client, user):
    response = client.patch(PROFILE_URL, {'username': 'sam_new'}, format='json')

    assert response.status_code == 200
    assert response.data['username'] == 'sam_new'
    user.refresh_from_db()
    assert user.username == 'sam_new'


def test_update_username_can_keep_own_name_in_different_case(client, user):
    response = client.patch(PROFILE_URL, {'username': 'SAM'}, format='json')

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.username == 'SAM'


def test_update_username_rejects_taken_name_case_insensitively(client):
    User.objects.create_user(username='Taken', email='t@example.com', password=OLD_PASSWORD)

    response = client.patch(PROFILE_URL, {'username': 'taken'}, format='json')

    assert response.status_code == 400
    assert 'username' in response.data


@pytest.mark.parametrize('bad', ['', '   ', 'has space', 'bad#char!'])
def test_update_username_rejects_invalid_names(client, user, bad):
    response = client.patch(PROFILE_URL, {'username': bad}, format='json')

    assert response.status_code == 400
    user.refresh_from_db()
    assert user.username == 'sam'


def test_update_does_not_change_email(client, user):
    client.patch(PROFILE_URL, {'username': 'sam2', 'email': 'hacker@example.com'}, format='json')

    user.refresh_from_db()
    assert user.email == 'sam@example.com'


# ---------- Change password ----------

def password_payload(**overrides):
    payload = {
        'old_password': OLD_PASSWORD,
        'new_password1': NEW_PASSWORD,
        'new_password2': NEW_PASSWORD,
    }
    payload.update(overrides)
    return payload


def test_change_password_requires_authentication(db):
    assert APIClient().post(PASSWORD_URL, password_payload(), format='json').status_code == 401


def test_change_password_success_and_token_rotation(client, user):
    old_token = Token.objects.create(user=user)

    response = client.post(PASSWORD_URL, password_payload(), format='json')

    assert response.status_code == 200
    user.refresh_from_db()
    assert user.check_password(NEW_PASSWORD)
    assert response.data['key'] != old_token.key
    assert not Token.objects.filter(key=old_token.key).exists()
    assert Token.objects.filter(key=response.data['key'], user=user).exists()


def test_change_password_rejects_wrong_old_password(client, user):
    response = client.post(PASSWORD_URL, password_payload(old_password='WrongPass#1'), format='json')

    assert response.status_code == 400
    assert 'old_password' in response.data
    user.refresh_from_db()
    assert user.check_password(OLD_PASSWORD)


def test_change_password_rejects_mismatched_passwords(client):
    response = client.post(
        PASSWORD_URL, password_payload(new_password2='Different#Pass2026'), format='json'
    )

    assert response.status_code == 400
    assert 'new_password2' in response.data


def test_change_password_rejects_same_password(client):
    response = client.post(
        PASSWORD_URL,
        password_payload(new_password1=OLD_PASSWORD, new_password2=OLD_PASSWORD),
        format='json',
    )

    assert response.status_code == 400
    assert 'new_password1' in response.data


@pytest.mark.parametrize('weak', ['password123', '12345678', 'short1!'])
def test_change_password_rejects_weak_passwords(client, user, weak):
    response = client.post(
        PASSWORD_URL, password_payload(new_password1=weak, new_password2=weak), format='json'
    )

    assert response.status_code == 400
    assert 'new_password1' in response.data
    user.refresh_from_db()
    assert user.check_password(OLD_PASSWORD)


def test_change_password_rejects_accounts_without_a_password(client, user):
    user.set_unusable_password()
    user.save()

    response = client.post(PASSWORD_URL, password_payload(), format='json')

    assert response.status_code == 400
    assert 'old_password' in response.data


def test_change_password_rejects_missing_fields(client):
    assert client.post(PASSWORD_URL, {}, format='json').status_code == 400


# ---------- Delete account ----------

def test_delete_requires_authentication(db):
    response = APIClient().delete(PROFILE_URL, {'confirmation': 'DELETE'}, format='json')

    assert response.status_code == 401


def test_delete_account_removes_user_and_their_data(client, user):
    document = Document.objects.create(user=user, title='Mine')
    add_attempt(user, document, 3, 5)

    response = client.delete(
        PROFILE_URL, {'confirmation': 'DELETE', 'password': OLD_PASSWORD}, format='json'
    )

    assert response.status_code == 204
    assert not User.objects.filter(pk=user.pk).exists()
    assert not Document.objects.filter(title='Mine').exists()
    assert not QuizAttempt.objects.exists()


def test_delete_account_does_not_touch_other_users(client, user):
    other = User.objects.create_user(username='other', email='o@example.com', password=OLD_PASSWORD)
    Document.objects.create(user=other, title='Theirs')

    client.delete(PROFILE_URL, {'confirmation': 'DELETE', 'password': OLD_PASSWORD}, format='json')

    assert User.objects.filter(pk=other.pk).exists()
    assert Document.objects.filter(title='Theirs').exists()


def test_delete_account_requires_the_confirmation_word(client, user):
    response = client.delete(
        PROFILE_URL, {'confirmation': 'delete', 'password': OLD_PASSWORD}, format='json'
    )

    assert response.status_code == 400
    assert 'confirmation' in response.data
    assert User.objects.filter(pk=user.pk).exists()


def test_delete_account_requires_the_correct_password(client, user):
    response = client.delete(
        PROFILE_URL, {'confirmation': 'DELETE', 'password': 'WrongPass#1'}, format='json'
    )

    assert response.status_code == 400
    assert 'password' in response.data
    assert User.objects.filter(pk=user.pk).exists()


def test_delete_account_without_password_works_for_accounts_without_one(client, user):
    user.set_unusable_password()
    user.save()

    response = client.delete(PROFILE_URL, {'confirmation': 'DELETE'}, format='json')

    assert response.status_code == 204
    assert not User.objects.filter(pk=user.pk).exists()


def test_delete_account_is_rate_limited(client):
    for _ in range(10):
        client.delete(PROFILE_URL, {'confirmation': 'nope'}, format='json')

    response = client.delete(PROFILE_URL, {'confirmation': 'nope'}, format='json')

    assert response.status_code == 429