"""User schemas: an email address is validated when it comes in, and returned the way it is stored."""
import pytest
from pydantic import ValidationError

from models import User
from schemas import UserCreate, UserResponse, UserUpdate


def test_response_contains_a_stored_address_that_new_users_could_not_have():
    stored = User(
        id=7, username="budi", email="a@b.local", hashed_password="hash", role="Viewer", is_active=True
    )
    assert UserResponse.model_validate(stored).model_dump(mode="json") == {
        "username": "budi",
        "email": "a@b.local",
        "first_name": None,
        "last_name": None,
        "role": "Viewer",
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
