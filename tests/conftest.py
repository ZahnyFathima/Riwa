import os
import tempfile

# Settings must be in place before anything imports app.config.
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["OUTBOX_WORKER_ENABLED"] = "false"
os.environ["UPLOAD_DIR"] = tempfile.mkdtemp(prefix="rawi-test-uploads-")
os.environ.setdefault("JWT_SECRET", "test-secret-" + "x9F2kQ7mZ4pL8wR1vB6nC3" * 2)
os.environ.setdefault("DATABASE_URL", os.environ.get("TEST_DATABASE_URL", ""))

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

from app import ratelimit  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import Base, SessionLocal, make_engine, set_engine  # noqa: E402

get_settings.cache_clear()

TEST_URL = os.environ.get("TEST_DATABASE_URL")
if not TEST_URL:
    raise RuntimeError("TEST_DATABASE_URL is not set (run tests via `make test` / `./tasks.ps1 test`).")
# Safety: the suite truncates every table, so refuse anything that isn't a *_test database.
if not (make_url(TEST_URL).database or "").endswith("_test"):
    raise RuntimeError("TEST_DATABASE_URL must point at a database whose name ends in _test")

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="session", autouse=True)
def _database():
    engine = make_engine(TEST_URL)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    cfg = Config(os.path.join(ROOT, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(ROOT, "alembic"))
    cfg.attributes["database_url"] = TEST_URL
    command.upgrade(cfg, "head")  # the schema under test is the one the migrations build
    set_engine(engine)
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def _clean(_database):
    yield
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with _database.begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    ratelimit.store.reset()


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
async def client():
    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
