"""User schemas: email and role are validated when they come in, and returned the way they are stored."""
import pytest
from pydantic import ValidationError

from models import User
from schemas import UserCreate, UserResponse, UserUpdate

NEW_USER = {"username": "budi", "email": "budi@example.com", "password": "rahasia-123"}


def test_response_contains_stored_values_that_new_users_could_not_have():
    stored = User(
        id=7, username="budi", email="a@b.local", hashed_password="hash", role="Hacker", is_active=True
    )
    assert UserResponse.model_validate(stored).model_dump(mode="json") == {
        "username": "budi",
        "email": "a@b.local",
        "first_name": None,
        "last_name": None,
        "role": "Hacker",
        "id": 7,
        "is_active": True,
        "created_at": None,
    }


@pytest.mark.parametrize("schema, other_fields", [
    (UserCreate, {"username": "budi", "password": "rahasia-123"}),
    (UserUpdate, {}),
])
def test_input_must_have_a_valid_address(schema, other_fields):
    assert schema(email="budi@example.com", **other_fields).email == "budi@example.com"
    with pytest.raises(ValidationError) as rejected:
        schema(email="a@b.local", **other_fields)
    assert [error["loc"] for error in rejected.value.errors()] == [("email",)]


@pytest.mark.parametrize("schema, other_fields, role", [
    (UserCreate, NEW_USER, "Hacker"),
    (UserCreate, NEW_USER, None),
    (UserUpdate, {}, "Hacker"),
])
def test_role_that_does_not_exist_is_rejected(schema, other_fields, role):
    with pytest.raises(ValidationError) as rejected:
        schema(role=role, **other_fields)
    assert [error["loc"] for error in rejected.value.errors()] == [("role",)]


def test_new_user_is_a_viewer_by_default():
    assert UserCreate(**NEW_USER).role == "Viewer"
