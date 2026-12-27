"""The access rules: who may do what. Everyone else gets a 403, and nothing is changed.

The endpoint functions are called directly, on in-memory tables. SQLite is synchronous, so the
few session methods that the endpoints use are wrapped."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from passlib.context import CryptContext
from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import Session

from auth import get_password_hash, verify_password
from database import Base
from models import Cabinet, Document, User
from routers import auth, cabinets, workflow
from schemas import UserCreate, UserUpdate
from schemas_cabinets import CabinetCreate, CabinetUpdate

yes, no = True, False

ROLES = ["SuperAdmin", "Admin", "DocumentManager", "Reviewer", "Viewer"]

# "own" document: the user uploaded it
POLICY = {
    #                                 SuperAdmin  Admin  DocumentManager  Reviewer  Viewer
    "list cabinets":                  (yes,       yes,   yes,             yes,      yes),
    "open cabinet":                   (yes,       yes,   yes,             yes,      yes),
    "create cabinet":                 (yes,       yes,   yes,             no,       no),
    "update cabinet":                 (yes,       yes,   yes,             no,       no),
    "delete cabinet":                 (yes,       yes,   yes,             no,       no),
    "add own document":               (yes,       yes,   yes,             no,       no),
    "add another user's document":    (yes,       yes,   no,              no,       no),
    "remove own document":            (yes,       yes,   yes,             no,       no),
    "remove another user's document": (yes,       yes,   no,              no,       no),
    "submit own document":            (yes,       yes,   yes,             yes,      yes),
    "submit another user's document": (yes,       yes,   no,              no,       no),
    "list users":                     (yes,       yes,   no,              no,       no),
}

# One user per role, named after it, and a colleague for the two roles that manage users
USERS = {**{role: role for role in ROLES}, "other SuperAdmin": "SuperAdmin", "other Admin": "Admin"}
# Each user owns the document with the same id. All documents are in the FILLED cabinet.
ANOTHERS = len(USERS)  # The document of "other Admin"
FILLED, EMPTY = 1, 2  # Cabinet ids
PASSWORD = "rahasia-123"


@compiles(JSONB, "sqlite")
def jsonb_in_sqlite(*args, **kwargs):
    """Documents have a JSONB column, which SQLAlchemy 2.0 cannot create in SQLite."""
    return "JSON"


@pytest.fixture
def db(monkeypatch):
    """The tables with the data described above. The audit log is off, and password hashes are fast."""
    async def no_log(*args):
        pass

    monkeypatch.setattr(auth, "log_action", no_log)
    monkeypatch.setattr(workflow, "log_action", no_log)
    monkeypatch.setattr("auth.pwd_context", CryptContext(schemes=["bcrypt"], bcrypt__rounds=4))
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([Cabinet(id=FILLED, name="Contracts"), Cabinet(id=EMPTY, name="Letters")])
        hashed_password = get_password_hash(PASSWORD)
        for number, (username, role) in enumerate(USERS.items(), start=1):
            session.add(User(
                id=number, username=username, email=f"user{number}@example.com",
                hashed_password=hashed_password, role=role,
            ))
            session.add(Document(
                id=number, owner_id=number, cabinet_id=FILLED, title="Contract", filename="contract.pdf",
                file_path="uploads/contract.pdf", file_type="application/pdf", file_size=1,
            ))
        session.flush()

        async def execute(query):
            return session.execute(query)

        async def scalar(query):
            return session.scalar(query)

        async def refresh(instance):
            session.refresh(instance)

        async def delete(instance):
            session.delete(instance)

        async def commit():
            session.flush()

        yield SimpleNamespace(
            execute=execute, scalar=scalar, refresh=refresh, delete=delete, commit=commit, add=session.add,
            session=session,
        )
    engine.dispose()


def account(db, username):
    return db.session.scalars(select(User).where(User.username == username)).one()


def contents(db):
    """All rows, including changes that an endpoint made but did not commit."""
    db.session.flush()
    return [db.session.execute(table.select()).all() for table in Base.metadata.sorted_tables]


def attempt(db, request, allowed):
    """Return the answer of an endpoint. If the request is not allowed, check that it is refused."""
    if allowed:
        return asyncio.run(request)
    before = contents(db)
    with pytest.raises(HTTPException) as refused:
        asyncio.run(request)
    assert refused.value.status_code == 403
    assert contents(db) == before


# --- the policy ---

READ_ONLY = {"list cabinets", "open cabinet", "list users"}
ACTIONS = {
    "list cabinets": lambda me, db: cabinets.list_cabinets_tree(me, db),
    "open cabinet": lambda me, db: cabinets.get_cabinet(FILLED, me, db),
    "create cabinet": lambda me, db: cabinets.create_cabinet(CabinetCreate(name="Taxes"), me, db),
    "update cabinet": lambda me, db: cabinets.update_cabinet(EMPTY, CabinetUpdate(name="Taxes"), me, db),
    "delete cabinet": lambda me, db: cabinets.delete_cabinet(EMPTY, me, db),
    "add own document": lambda me, db: cabinets.add_document_to_cabinet(EMPTY, me.id, me, db),
    "add another user's document": lambda me, db: cabinets.add_document_to_cabinet(EMPTY, ANOTHERS, me, db),
    "remove own document": lambda me, db: cabinets.remove_document_from_cabinet(FILLED, me.id, me, db),
    "remove another user's document": lambda me, db: cabinets.remove_document_from_cabinet(FILLED, ANOTHERS, me, db),
    "submit own document": lambda me, db: workflow.submit_for_approval(me.id, me, db),
    "submit another user's document": lambda me, db: workflow.submit_for_approval(ANOTHERS, me, db),
    "list users": lambda me, db: auth.list_users(current_user=me, db=db),
}


@pytest.mark.parametrize("action, role, allowed", [
    (action, role, allowed) for action, row in POLICY.items() for role, allowed in zip(ROLES, row)
])
def test_policy(db, action, role, allowed):
    before = contents(db)
    attempt(db, ACTIONS[action](account(db, role), db), allowed)
    if allowed and action not in READ_ONLY:
        assert contents(db) != before


# --- accounts ---

@pytest.mark.parametrize("actor, role, allowed", [
    ("SuperAdmin", "SuperAdmin", yes),
    ("Admin", "SuperAdmin", no),
    ("Admin", "Admin", yes),
    ("DocumentManager", "Viewer", no),
])
def test_creating_an_account(db, actor, role, allowed):
    new_user = UserCreate(username="budi", email="budi@example.com", password=PASSWORD, role=role)
    created = attempt(db, auth.create_user(new_user, account(db, actor), db), allowed)
    if allowed:
        assert created.role == role


@pytest.mark.parametrize("actor, target, changes, allowed", [
    # An Admin changes every account except those of SuperAdmins
    ("Admin", "Viewer", {"email": "new@example.com"}, yes),
    ("Admin", "other Admin", {"email": "new@example.com"}, yes),
    ("Admin", "SuperAdmin", {"username": "new"}, no),
    ("Admin", "SuperAdmin", {"email": "new@example.com"}, no),
    ("Admin", "SuperAdmin", {"first_name": "New"}, no),
    ("Admin", "SuperAdmin", {"last_name": "New"}, no),
    ("Admin", "SuperAdmin", {"password": "new-password"}, no),
    ("Admin", "SuperAdmin", {"role": "Viewer"}, no),
    ("SuperAdmin", "other SuperAdmin", {"email": "new@example.com"}, yes),
    ("SuperAdmin", "other SuperAdmin", {"role": "Viewer"}, yes),
    ("DocumentManager", "Viewer", {"email": "new@example.com"}, no),
    # Only a SuperAdmin gives someone the role SuperAdmin
    ("SuperAdmin", "Viewer", {"role": "SuperAdmin"}, yes),
    ("Admin", "Viewer", {"role": "SuperAdmin"}, no),
    ("Admin", "Viewer", {"role": "Admin"}, yes),
    # Nobody changes their own role, but sending the current one is not a change
    ("SuperAdmin", "SuperAdmin", {"role": "Admin"}, no),
    ("Admin", "Admin", {"role": "SuperAdmin"}, no),
    ("Admin", "Admin", {"role": "Viewer"}, no),
    ("Viewer", "Viewer", {"role": "Admin"}, no),
    ("SuperAdmin", "SuperAdmin", {"role": "SuperAdmin"}, yes),
    ("Admin", "Admin", {"role": "Admin"}, yes),
    ("Viewer", "Viewer", {"role": "Viewer"}, yes),
    # A refused role refuses the whole request
    ("Admin", "Viewer", {"email": "new@example.com", "role": "SuperAdmin"}, no),
    ("Viewer", "Viewer", {"email": "new@example.com", "role": "Admin"}, no),
])
def test_changing_an_account(db, actor, target, changes, allowed):
    request = auth.update_user(account(db, target).id, UserUpdate(**changes), account(db, actor), db)
    updated = attempt(db, request, allowed)
    if allowed:
        assert {field: getattr(updated, field) for field in changes} == changes


@pytest.mark.parametrize("role", ROLES)
def test_everyone_can_change_the_other_fields_of_their_own_account(db, role):
    """These are the fields that the Profile page sends."""
    me = account(db, role)
    changes = {"username": "budi", "email": "budi@example.com", "first_name": "Budi", "last_name": "Santoso"}
    updated = asyncio.run(auth.update_user(me.id, UserUpdate(**changes, password="rahasia-456"), me, db))
    assert {field: getattr(updated, field) for field in changes} == changes
    assert verify_password("rahasia-456", updated.hashed_password)
    assert updated.role == role


# --- inactive users ---

@pytest.fixture
def token_settings(monkeypatch):
    """routers.auth imports the settings by name, so they have to be set there as well."""
    for module in ("auth", "routers.auth"):
        monkeypatch.setattr(f"{module}.SECRET_KEY", "a-key-that-only-the-tests-use")
        monkeypatch.setattr(f"{module}.ALGORITHM", "HS256")


def login(db, password=PASSWORD):
    form = OAuth2PasswordRequestForm(username="Viewer", password=password)
    return asyncio.run(auth.login_for_access_token(form, db))["access_token"]


def test_active_user_can_log_in_and_use_the_token(db, token_settings):
    token = login(db)
    assert asyncio.run(auth.get_current_user(token, db)) is account(db, "Viewer")


def test_inactive_user_cannot_log_in(db, token_settings):
    account(db, "Viewer").is_active = False
    with pytest.raises(HTTPException) as refused:
        login(db)
    assert (refused.value.status_code, refused.value.detail) == (403, "User is inactive")


def test_wrong_password_does_not_reveal_that_the_user_is_inactive(db):
    account(db, "Viewer").is_active = False
    with pytest.raises(HTTPException) as refused:
        login(db, "wrong-password")
    assert (refused.value.status_code, refused.value.detail) == (401, "Incorrect username or password")


def test_token_stops_working_when_the_user_becomes_inactive(db, token_settings):
    token = login(db)
    account(db, "Viewer").is_active = False
    with pytest.raises(HTTPException) as refused:
        asyncio.run(auth.get_current_user(token, db))
    assert (refused.value.status_code, refused.value.detail) == (401, "Could not validate credentials")
