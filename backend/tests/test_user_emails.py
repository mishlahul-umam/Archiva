"""POST /users and PUT /users/{id} must refuse the email of another user with a 400, not crash.

The endpoint functions are called directly, on an in-memory users table. SQLite is synchronous,
so the few session methods that the endpoints use are wrapped."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from models import User
from routers import auth
from schemas import UserCreate, UserUpdate

ADMIN = SimpleNamespace(id=1, role="SuperAdmin")


@pytest.fixture
def db(monkeypatch):
    """A users table with admin (id 1) and budi (id 2), and the audit log switched off."""
    async def no_log(*args):
        pass

    monkeypatch.setattr(auth, "log_action", no_log)
    engine = create_engine("sqlite://")
    User.__table__.create(engine)
    with Session(engine) as session:
        session.add_all([
            User(username="admin", email="admin@archiva.com", hashed_password="hash"),
            User(username="budi", email="budi@example.com", hashed_password="hash"),
        ])
        session.flush()

        async def execute(query):
            return session.execute(query)

        async def scalar(query):
            return session.scalar(query)

        async def refresh(instance):
            session.refresh(instance)

        async def commit():
            session.flush()

        yield SimpleNamespace(execute=execute, scalar=scalar, refresh=refresh, commit=commit, add=session.add)
    engine.dispose()


def create(db, username, email):
    user = UserCreate(username=username, email=email, password="rahasia-123")
    return asyncio.run(auth.create_user(user, current_user=ADMIN, db=db))


def update(db, user_id, **changes):
    return asyncio.run(auth.update_user(user_id, UserUpdate(**changes), current_user=ADMIN, db=db))


def test_new_user_with_a_new_email_is_created(db):
    assert create(db, "siti", "siti@example.com").email == "siti@example.com"


def test_new_user_with_the_email_of_another_user_is_refused(db):
    with pytest.raises(HTTPException) as refused:
        create(db, "siti", "budi@example.com")
    assert refused.value.status_code == 400
    assert refused.value.detail == "Email already registered"


def test_user_can_get_a_new_email(db):
    assert update(db, 2, email="budi@example.org").email == "budi@example.org"


def test_user_can_keep_their_own_email_while_changing_something_else(db):
    updated = update(db, 2, email="budi@example.com", first_name="Budi")
    assert (updated.email, updated.first_name) == ("budi@example.com", "Budi")


def test_user_cannot_take_the_email_of_another_user(db):
    with pytest.raises(HTTPException) as refused:
        update(db, 2, email="admin@archiva.com")
    assert refused.value.status_code == 400
    assert refused.value.detail == "Email already registered"
