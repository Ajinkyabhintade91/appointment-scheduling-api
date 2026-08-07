"""Registration, login, and token handling."""

from conftest import auth_header, login, register

from appointment_api.security import (
    MAX_PASSWORD_BYTES,
    PasswordTooLongError,
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
import pytest


def test_healthz(client):
    assert client.get("/healthz").json() == {"status": "ok"}


def test_register_then_login(client):
    user = register(client, "a@example.com")
    assert user["email"] == "a@example.com"
    assert user["role"] == "customer"
    assert "hashed_password" not in user  # never leak the hash

    token = login(client, "a@example.com")
    me = client.get("/auth/me", headers=auth_header(token))
    assert me.status_code == 200
    assert me.json()["email"] == "a@example.com"


def test_duplicate_email_rejected(client):
    register(client, "dup@example.com")
    again = client.post(
        "/auth/register",
        json={
            "email": "dup@example.com",
            "password": "password123",
            "full_name": "Someone Else",
            "role": "customer",
        },
    )
    assert again.status_code == 409


def test_wrong_password_rejected(client):
    register(client, "b@example.com")
    response = client.post(
        "/auth/login", json={"email": "b@example.com", "password": "wrong-password"}
    )
    assert response.status_code == 401


def test_unknown_email_gives_same_error_as_wrong_password(client):
    """The login endpoint must not reveal which emails are registered."""
    register(client, "known@example.com")
    wrong_pw = client.post(
        "/auth/login", json={"email": "known@example.com", "password": "nope-not-it"}
    )
    unknown = client.post(
        "/auth/login", json={"email": "nobody@example.com", "password": "nope-not-it"}
    )
    assert wrong_pw.status_code == unknown.status_code == 401
    assert wrong_pw.json()["detail"] == unknown.json()["detail"]


def test_me_requires_authentication(client):
    assert client.get("/auth/me").status_code == 401


def test_garbage_token_rejected(client):
    assert client.get("/auth/me", headers=auth_header("not-a-jwt")).status_code == 401


def test_token_signed_with_other_secret_rejected(client):
    """A token this server did not sign must not be accepted."""
    import jwt

    forged = jwt.encode(
        {"sub": "1"}, "a-different-secret-also-long-enough-for-hs256", algorithm="HS256"
    )
    assert client.get("/auth/me", headers=auth_header(forged)).status_code == 401


def test_expired_token_rejected(client):
    register(client, "exp@example.com")
    expired = create_access_token(1, expires_minutes=-5)
    assert client.get("/auth/me", headers=auth_header(expired)).status_code == 401


def test_valid_token_for_deleted_user_rejected(client, db):
    """A well-formed token whose subject no longer exists is not authentication."""
    from appointment_api.models import User

    user = register(client, "gone@example.com")
    token = create_access_token(user["id"])

    session_user = db.get(User, user["id"])
    db.delete(session_user)
    db.commit()

    assert client.get("/auth/me", headers=auth_header(token)).status_code == 401


# --- unit-level password handling ------------------------------------------

def test_password_round_trip():
    hashed = hash_password("correct horse battery staple")
    assert verify_password("correct horse battery staple", hashed)
    assert not verify_password("something else", hashed)


def test_overlong_password_rejected_not_truncated():
    """bcrypt ignores bytes past 72; truncating would make distinct passwords equal."""
    too_long = "x" * (MAX_PASSWORD_BYTES + 1)
    with pytest.raises(PasswordTooLongError):
        hash_password(too_long)


def test_verify_handles_malformed_hash():
    assert verify_password("anything", "not-a-real-bcrypt-hash") is False


def test_decode_rejects_bad_token():
    assert decode_access_token("garbage") is None
