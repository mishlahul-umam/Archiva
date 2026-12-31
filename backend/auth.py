from passlib.context import CryptContext
from datetime import datetime, timedelta, timezone
from typing import Optional
from jose import JWTError, jwt
import os
from dotenv import load_dotenv

load_dotenv()

# The checks take the value from the environment and return the value to use. The backend refuses to
# start with a bad one. The messages never contain the value: they end up in logs.

def check_secret_key(value):
    if not value or len(value) < 32 or value == "replace-with-a-long-random-secret":
        raise RuntimeError(
            "SECRET_KEY must be a random value of at least 32 characters, not the one of .env.example. "
            'Create one with: python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    return value

def check_algorithm(value):
    algorithm = value or "HS256"
    if algorithm not in ("HS256", "HS384", "HS512"):
        raise RuntimeError("ALGORITHM must be HS256, HS384 or HS512.")
    return algorithm

def check_positive_integer(name, value, default):
    try:
        number = int(value or default)
    except ValueError:
        number = 0  # Not raised here: Python would add the ValueError, which contains the value
    if number < 1:
        raise RuntimeError(f"{name} must be an integer of at least 1.")
    return number

SECRET_KEY = check_secret_key(os.getenv("SECRET_KEY"))
ALGORITHM = check_algorithm(os.getenv("ALGORITHM"))
ACCESS_TOKEN_EXPIRE_MINUTES = check_positive_integer(
    "ACCESS_TOKEN_EXPIRE_MINUTES", os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES"), default=30
)

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password):
    return pwd_context.hash(password)

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=15)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt
