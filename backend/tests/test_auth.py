"""backend/auth.py: the settings it accepts at startup, and the lifetime of a token."""
import importlib
import sys
import time
import traceback
from datetime import timedelta
from pathlib import Path

import pytest
from dotenv import dotenv_values
from jose import jwt

import auth


# --- settings ---

def test_secret_key_of_32_characters_is_accepted():
    assert auth.check_secret_key("k" * 32) == "k" * 32


@pytest.mark.parametrize("value", [None, "", "k" * 31, "replace-with-a-long-random-secret"])
def test_bad_secret_key_is_refused_with_instructions(value):
    with pytest.raises(RuntimeError, match="SECRET_KEY.*32 characters") as refused:
        auth.check_secret_key(value)
    assert 'python -c "import secrets; print(secrets.token_urlsafe(48))"' in str(refused.value)


def test_key_of_the_example_file_is_refused():
    """It is public. If someone changes it there, it has to change in auth.py as well."""
    example = dotenv_values(Path(__file__).parents[1] / ".env.example")
    with pytest.raises(RuntimeError):
        auth.check_secret_key(example["SECRET_KEY"])


@pytest.mark.parametrize("value, algorithm", [
    (None, "HS256"), ("", "HS256"), ("HS256", "HS256"), ("HS384", "HS384"), ("HS512", "HS512"),
])
def test_algorithm_is_hs256_by_default(value, algorithm):
    assert auth.check_algorithm(value) == algorithm


@pytest.mark.parametrize("value", ["none", "hs256", "RS256"])
def test_other_algorithm_is_refused(value):
    with pytest.raises(RuntimeError, match="ALGORITHM"):
        auth.check_algorithm(value)


@pytest.mark.parametrize("value, number", [(None, 30), ("", 30), ("1", 1), ("120", 120)])
def test_positive_integer_has_a_default(value, number):
    assert auth.check_positive_integer("LIMIT", value, default=30) == number


@pytest.mark.parametrize("value", ["0", "-5", "1.5", "30 minutes"])
def test_anything_but_a_positive_integer_is_refused(value):
    with pytest.raises(RuntimeError, match="LIMIT"):
        auth.check_positive_integer("LIMIT", value, default=30)


@pytest.mark.parametrize("check", [
    auth.check_secret_key,
    auth.check_algorithm,
    lambda value: auth.check_positive_integer("LIMIT", value, default=30),
], ids=["secret key", "algorithm", "positive integer"])
def test_refused_value_is_not_in_the_log(check):
    """Neither in the message nor in a chained error. A key can be in the wrong variable by mistake."""
    value = "short-real-key"
    with pytest.raises(RuntimeError) as refused:
        check(value)
    assert value not in "".join(traceback.format_exception(refused.value))


@pytest.mark.parametrize("name, value", [
    ("SECRET_KEY", "k" * 31),
    ("ALGORITHM", "none"),
    ("ACCESS_TOKEN_EXPIRE_MINUTES", "0"),
])
def test_import_fails_with_a_bad_setting(monkeypatch, name, value):
    """The tests above call the checks. This one proves that auth.py does so for each setting."""
    monkeypatch.setenv(name, value)
    monkeypatch.delitem(sys.modules, "auth")
    with pytest.raises(RuntimeError, match=name):
        importlib.import_module("auth")


# --- tokens ---

@pytest.mark.filterwarnings("error")  # datetime.utcnow() is deprecated
@pytest.mark.parametrize("lifetime, seconds", [(timedelta(minutes=30), 30 * 60), (None, 15 * 60)])
def test_token_expires_after_its_lifetime(lifetime, seconds):
    earliest = int(time.time()) + seconds  # "exp" has no fractions of a second
    token = auth.create_access_token({"sub": "budi"}, lifetime)
    assert earliest <= jwt.get_unverified_claims(token)["exp"] <= time.time() + seconds
