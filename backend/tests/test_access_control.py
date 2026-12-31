"""The access rules: who may do what, who can log in, and which documents can be approved.
A refused request changes nothing.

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

from auth import create_access_token, get_password_hash, verify_password
from database import Base
from models import AuditLog, Cabinet, Document, User
from routers import auth, cabinets, documents, workflow
from schemas import UserCreate, UserUpdate
from schemas_cabinets import CabinetCreate, CabinetUpdate
from schemas_doc_group import DocumentResponse
from services.audit_service import log_action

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
UNKNOWN = 99  # No user and no document has this id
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


def refusal(db, request):
    """Return the status code and the message of a request that is refused, and check that nothing changed."""
    before = contents(db)
    with pytest.raises(HTTPException) as refused:
        asyncio.run(request)
    assert contents(db) == before
    return refused.value.status_code, refused.value.detail


def attempt(db, request, allowed):
    """Return the answer of an endpoint. If the request is not allowed, check that it is refused."""
    if allowed:
        return asyncio.run(request)
    assert refusal(db, request)[0] == 403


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
    # The same for being active: SuperAdmins and Admins change it, but never for themselves
    ("SuperAdmin", "other SuperAdmin", {"is_active": False}, yes),
    ("Admin", "other Admin", {"is_active": False}, yes),
    ("Admin", "SuperAdmin", {"is_active": False}, no),
    ("DocumentManager", "Viewer", {"is_active": False}, no),
    ("SuperAdmin", "SuperAdmin", {"is_active": False}, no),
    ("Admin", "Admin", {"is_active": False}, no),
    ("Viewer", "Viewer", {"is_active": False}, no),
    ("Admin", "Admin", {"is_active": True}, yes),
    ("Viewer", "Viewer", {"is_active": True}, yes),
    # One refused field refuses the whole request
    ("Admin", "Viewer", {"email": "new@example.com", "role": "SuperAdmin"}, no),
    ("Viewer", "Viewer", {"email": "new@example.com", "role": "Admin"}, no),
    ("Admin", "Viewer", {"is_active": False, "role": "SuperAdmin"}, no),
    ("Viewer", "Viewer", {"email": "new@example.com", "is_active": False}, no),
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


# --- tokens belong to a user id, not to a username ---

def rename(db, username, new_username):
    """The user changes their own username. Return the user."""
    user = account(db, username)
    return asyncio.run(auth.update_user(user.id, UserUpdate(username=new_username), user, db))


def test_token_keeps_working_after_its_owner_is_renamed(db, token_settings):
    token = login(db)
    viewer = rename(db, "Viewer", "budi")
    assert asyncio.run(auth.get_current_user(token, db)) is viewer


def test_token_never_opens_the_account_that_took_the_former_username(db, token_settings):
    token = login(db)
    viewer = rename(db, "Viewer", "budi")
    rename(db, "Admin", "Viewer")
    assert asyncio.run(auth.get_current_user(token, db)) is viewer


@pytest.mark.parametrize("claims", [
    {},
    {"id": None},
    {"id": "5"},   # The Viewer has id 5, but as an integer
    {"id": 5.0},
    {"id": True},  # Equal to 1 in Python, the id of the SuperAdmin
    {"id": UNKNOWN},
], ids=str)
def test_token_without_the_id_of_a_user_is_refused(db, token_settings, claims):
    token = create_access_token({"sub": "Viewer", "role": "Viewer", **claims})
    with pytest.raises(HTTPException) as refused:
        asyncio.run(auth.get_current_user(token, db))
    assert (refused.value.status_code, refused.value.detail) == (401, "Could not validate credentials")


# --- users are deactivated, never deleted ---

@pytest.fixture
def audit_log(db, monkeypatch):
    """Switch the audit log on. Return a function that reads its entries: user id, action, details."""
    monkeypatch.setattr(auth, "log_action", log_action)

    def entries():
        columns = select(AuditLog.user_id, AuditLog.action, AuditLog.details).order_by(AuditLog.id)
        return [tuple(entry) for entry in db.session.execute(columns)]

    return entries


def change(db, username, **changes):
    """An Admin sends PUT /users/{id} for this user."""
    request = auth.update_user(account(db, username).id, UserUpdate(**changes), account(db, "other Admin"), db)
    return asyncio.run(request)


def deactivate(db, username):
    """An Admin sends DELETE /users/{id} for this user."""
    return asyncio.run(auth.deactivate_user(account(db, username).id, account(db, "other Admin"), db))


@pytest.mark.parametrize("actor, target, refused", [
    ("SuperAdmin", "other SuperAdmin", None),
    ("Admin", "other Admin", None),
    ("Admin", "SuperAdmin", (403, "Admins cannot deactivate Super Admins")),
    ("SuperAdmin", "SuperAdmin", (400, "Cannot deactivate yourself")),
    ("Admin", "Admin", (400, "Cannot deactivate yourself")),
    ("DocumentManager", "Viewer", (403, "Not authorized to deactivate users")),
    ("Viewer", "Viewer", (403, "Not authorized to deactivate users")),
    ("Admin", UNKNOWN, (404, "User not found")),
    ("Viewer", UNKNOWN, (403, "Not authorized to deactivate users")),
])
def test_deactivating_with_delete(db, actor, target, refused):
    user_id = UNKNOWN if target == UNKNOWN else account(db, target).id
    request = auth.deactivate_user(user_id, account(db, actor), db)
    if refused:
        assert refusal(db, request) == refused
    else:
        asyncio.run(request)
        assert not account(db, target).is_active


def test_admin_cannot_touch_an_inactive_super_admin_either(db):
    target, me = account(db, "SuperAdmin"), account(db, "Admin")
    target.is_active = False
    assert refusal(db, auth.deactivate_user(target.id, me, db))[0] == 403
    assert refusal(db, auth.update_user(target.id, UserUpdate(is_active=True), me, db))[0] == 403


def test_deactivating_changes_nothing_but_the_status(db):
    """The documents, cabinets and audit entries stay, and still belong to the user."""
    manager = account(db, "DocumentManager")
    db.session.add_all([Cabinet(name="Taxes", owner_id=manager.id), AuditLog(user_id=manager.id, action="LOGIN")])
    before = contents(db)
    deactivate(db, "DocumentManager")
    assert not manager.is_active
    manager.is_active = True
    assert contents(db) == before


@pytest.mark.parametrize("send", [
    pytest.param(lambda db: deactivate(db, "Viewer"), id="DELETE"),
    pytest.param(lambda db: change(db, "Viewer", is_active=False), id="PUT"),
])
def test_deactivating_is_logged_once(db, audit_log, send):
    send(db)
    send(db)  # Already inactive: not an error, and not another entry
    assert audit_log() == [(account(db, "other Admin").id, "DEACTIVATE_USER", "Deactivated user Viewer")]


def test_reactivating_is_logged_once(db, audit_log):
    account(db, "Viewer").is_active = False
    assert change(db, "Viewer", is_active=True).is_active
    change(db, "Viewer", is_active=True)
    assert audit_log() == [(account(db, "other Admin").id, "REACTIVATE_USER", "Reactivated user Viewer")]


def test_other_changes_in_the_same_request_are_logged_as_well(db, audit_log):
    change(db, "Viewer", is_active=False, first_name="Budi")
    assert [action for _, action, _ in audit_log()] == ["DEACTIVATE_USER", "UPDATE_USER"]


def test_user_is_locked_out_until_reactivated(db, token_settings):
    token = login(db)
    deactivate(db, "Viewer")
    with pytest.raises(HTTPException) as refused:
        login(db)
    assert (refused.value.status_code, refused.value.detail) == (403, "User is inactive")
    with pytest.raises(HTTPException) as refused:
        asyncio.run(auth.get_current_user(token, db))
    assert refused.value.status_code == 401

    change(db, "Viewer", is_active=True)
    assert asyncio.run(auth.get_current_user(login(db), db)) is account(db, "Viewer")


def test_admin_still_sees_deactivated_users_in_the_list(db):
    deactivate(db, "Viewer")
    users = asyncio.run(auth.list_users(current_user=account(db, "Admin"), db=db))
    assert {user.username: user.is_active for user in users} == {**dict.fromkeys(USERS, True), "Viewer": False}


@pytest.mark.parametrize("taken", [{"username": "Viewer"}, {"email": "user5@example.com"}], ids=str)
def test_username_and_email_of_a_deactivated_user_stay_taken(db, taken):
    deactivate(db, "Viewer")
    me = account(db, "Admin")
    new_user = UserCreate(**{"username": "budi", "email": "budi@example.com", "password": PASSWORD, **taken})
    assert refusal(db, auth.create_user(new_user, me, db))[0] == 400
    assert refusal(db, auth.update_user(me.id, UserUpdate(**taken), me, db))[0] == 400


def listed_owners(db):
    """GET /documents with its response model: the owner of each document, by document id."""
    listed = asyncio.run(documents.list_documents(search=None, current_user=account(db, "Admin"), db=db))
    answer = [DocumentResponse.model_validate(document) for document in listed]
    return {document.id: document.owner_id for document in answer}


def test_documents_of_a_deactivated_user_are_still_listed(db):
    before = listed_owners(db)
    deactivate(db, "DocumentManager")
    assert listed_owners(db) == before


def test_document_without_an_owner_is_listed(db):
    """Older versions deleted users, which left such documents behind."""
    db.session.get(Document, 3).owner_id = None
    assert listed_owners(db) == {1: 1, 2: 2, 3: None, 4: 4, 5: 5, 6: 6, 7: 7}


# --- approve and reject ---

DECISIONS = {workflow.approve_document: "approved", workflow.reject_document: "rejected"}


@pytest.mark.parametrize("decide, decision", DECISIONS.items())
def test_pending_document_can_be_approved_or_rejected(db, decide, decision):
    document = db.session.get(Document, 1)
    document.status = "pending"
    asyncio.run(decide(document.id, account(db, "Reviewer"), db))
    assert document.status == decision


@pytest.mark.parametrize("decide", DECISIONS)
@pytest.mark.parametrize("status", ["draft", "approved", "rejected", "archived"])
def test_document_that_is_not_pending_cannot_be_approved_or_rejected(db, decide, status):
    document = db.session.get(Document, 1)
    document.status = status
    request = decide(document.id, account(db, "Reviewer"), db)
    assert refusal(db, request) == (400, "Document is not pending approval")


@pytest.mark.parametrize("decide", DECISIONS)
def test_role_is_checked_before_the_document_and_the_document_before_its_status(db, decide):
    draft = 1
    assert refusal(db, decide(draft, account(db, "Viewer"), db))[0] == 403
    assert refusal(db, decide(UNKNOWN, account(db, "Viewer"), db))[0] == 403
    assert refusal(db, decide(UNKNOWN, account(db, "Reviewer"), db))[0] == 404
