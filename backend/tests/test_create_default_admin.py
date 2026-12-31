"""create_default_admin.py: the account that it creates, and its password, which is shown only once."""
import asyncio
import re
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from passlib.context import CryptContext
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session

import create_default_admin as script
from auth import verify_password
from models import User


@pytest.fixture
def session(monkeypatch):
    """An empty users table in memory, which the script uses as its database. SQLite is synchronous, so
    the session methods that the script awaits are wrapped. Password hashes are fast."""
    monkeypatch.setattr("auth.pwd_context", CryptContext(schemes=["bcrypt"], bcrypt__rounds=4))
    engine = create_engine("sqlite://")
    User.__table__.create(engine)
    with Session(engine) as session:
        async def execute(query):
            return session.execute(query)

        async def commit():
            session.commit()

        @asynccontextmanager
        async def open_session():
            yield SimpleNamespace(execute=execute, commit=commit, add=session.add)

        monkeypatch.setattr(script, "AsyncSessionLocal", open_session)
        yield session
    engine.dispose()


def run(capsys):
    """Run the script and return what it printed."""
    asyncio.run(script.create_default_admin())
    return capsys.readouterr().out


def test_admin_can_log_in_with_the_printed_password(session, capsys):
    output = run(capsys)
    [password] = re.findall(r"^Password: (\S+)$", output, re.MULTILINE)
    admin = session.scalars(select(User)).one()
    assert (admin.username, admin.email, admin.role) == ("admin", "admin@archiva.com", "SuperAdmin")
    assert admin.is_active
    assert verify_password(password, admin.hashed_password)
    assert output.count(password) == 1
    assert "after the first login" in output


def test_password_is_different_every_time(session, capsys):
    first = run(capsys)
    session.execute(delete(User))
    assert run(capsys) != first


def test_existing_admin_is_not_changed(session, capsys):
    session.add(User(username="admin", email="me@example.com", hashed_password="hash", role="Viewer"))
    session.commit()
    assert run(capsys) == "Admin user already exists.\n"
    admin = session.scalars(select(User)).one()
    assert (admin.email, admin.hashed_password, admin.role) == ("me@example.com", "hash", "Viewer")
