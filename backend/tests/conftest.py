"""Settings and helpers for all tests.

The settings are set before the application is imported, and load_dotenv() keeps existing variables. So the
tests never use a real .env: they cannot reach a real database or sign a token with a real key."""
import os

from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.compiler import compiles

os.environ["DATABASE_URL"] = "postgresql+asyncpg://test:test@localhost/archiva_test"
os.environ["SECRET_KEY"] = "a-dummy-key-that-only-the-tests-use-for-tokens"
os.environ["ALGORITHM"] = "HS256"
os.environ["ACCESS_TOKEN_EXPIRE_MINUTES"] = "30"
os.environ["MAX_UPLOAD_MB"] = "100"


@compiles(JSONB, "sqlite")
def jsonb_in_sqlite(*args, **kwargs):
    """Documents have a JSONB column, which SQLAlchemy 2.0 cannot create in SQLite."""
    return "JSON"
