"""The checks of create_superuser.py. The questions it asks in the terminal are not tested."""
import asyncio
from types import SimpleNamespace

import pytest
from email_validator import EmailNotValidError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from create_superuser import check_email, check_password, check_username, find_duplicate
from models import User


# --- username ---

def test_username_is_stored_without_surrounding_spaces():
    assert check_username(" budi ") == "budi"


@pytest.mark.parametrize("username", ["", "   "])
def test_empty_username_is_rejected(username):
    with pytest.raises(ValueError):
        check_username(username)


# --- email ---

@pytest.mark.parametrize("typed, stored", [
    ("admin@archiva.com", "admin@archiva.com"),
    ("you@example.com", "you@example.com"),
    ("me@mail.co.id", "me@mail.co.id"),
    (" Budi@EXAMPLE.com ", "Budi@example.com"),  # the API stores the same form
])
def test_valid_email_is_accepted(typed, stored):
    assert check_email(typed) == stored


@pytest.mark.parametrize("email", ["tester@example.test", "me@localhost", "me@company.local", "budi", ""])
def test_email_that_the_api_would_reject_is_rejected(email):
    with pytest.raises(EmailNotValidError):
        check_email(email)


# --- password ---

def test_password_of_8_characters_is_accepted():
    assert check_password("rahasia1", "rahasia1") == "rahasia1"


@pytest.mark.parametrize("password, repeated, reason", [
    ("rahasia", "rahasia", "8 characters"),
    ("", "", "8 characters"),
    ("rahasia1", "rahasia2", "different"),
])
def test_short_or_mistyped_password_is_rejected(password, repeated, reason):
    with pytest.raises(ValueError, match=reason):
        check_password(password, repeated)


# --- unique columns ---

@pytest.fixture
def session():
    """A users table with one user, in memory. SQLite is synchronous, so scalar() is wrapped."""
    engine = create_engine("sqlite://")
    User.__table__.create(engine)
    with Session(engine) as sync_session:
        sync_session.add(User(username="admin", email="admin@archiva.com", hashed_password="hash"))
        sync_session.flush()

        async def scalar(query):
            return sync_session.scalar(query)

        yield SimpleNamespace(scalar=scalar)
    engine.dispose()


@pytest.mark.parametrize("username, email, duplicate", [
    ("budi", "budi@example.com", None),
    ("admin", "budi@example.com", "username"),
    ("budi", "admin@archiva.com", "email"),
])
def test_username_and_email_of_another_user_are_found(session, username, email, duplicate):
    assert asyncio.run(find_duplicate(session, username, email)) == duplicate
