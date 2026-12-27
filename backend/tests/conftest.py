"""Settings required to import the routers. They are set before any .env file is loaded, and
load_dotenv() keeps existing variables, so the tests can never reach a real database."""
import os

os.environ["DATABASE_URL"] = "postgresql+asyncpg://test:test@localhost/archiva_test"
os.environ["ACCESS_TOKEN_EXPIRE_MINUTES"] = "30"
