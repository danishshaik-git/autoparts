"""Isolated PostgreSQL test fixtures for Galaxy AutoParts API tests.

Safety guarantees:
- NEVER touches `galaxy_autoparts_dev`. Fails loudly if the resolved database
  name is `galaxy_autoparts_dev` or does not contain `test`.
- Never reads or prints `.env`, database URLs, passwords, or secrets.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

DEV_DB_NAME = "galaxy_autoparts_dev"
DEFAULT_TEST_DB_NAME = "galaxy_autoparts_test"


def _resolve_test_database_url() -> str:
    explicit = os.environ.get("TEST_DATABASE_URL", "").strip()
    if explicit:
        url = explicit
    else:
        raw_base = os.environ.get("DATABASE_URL", "").strip()
        if not raw_base:
            env_path = BACKEND_DIR / ".env"
            if env_path.is_file():
                raw_base = str(dotenv_values(env_path).get("DATABASE_URL") or "").strip()
        if not raw_base:
            raise RuntimeError(
                "TEST_DATABASE_URL is not set and no base PostgreSQL server configuration "
                "was found. Set TEST_DATABASE_URL pointing to a disposable test database."
            )
        parsed = urlparse(raw_base)
        url = urlunparse(parsed._replace(path=f"/{DEFAULT_TEST_DB_NAME}"))

    parsed_test = urlparse(url)
    db_name = parsed_test.path.lstrip("/").strip()
    if not db_name:
        raise RuntimeError("TEST_DATABASE_URL does not contain a database name.")
    if db_name.lower() == DEV_DB_NAME:
        raise RuntimeError(
            f"Refusing to run tests against development database '{DEV_DB_NAME}'!"
        )
    if "test" not in db_name.lower():
        raise RuntimeError(
            f"Refusing to run tests against '{db_name}': test database name must contain 'test'."
        )
    return url


TEST_DATABASE_URL = _resolve_test_database_url()

# Force app.database and app.auth to bind to the isolated test DB and dummy secret
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ.setdefault("AUTH_SECRET_KEY", "test-only-auth-secret-key-at-least-32-chars")
os.environ.setdefault("APP_ENV", "development")
os.environ.setdefault("AUTH_COOKIE_SECURE", "false")

from app.auth import hash_password, login_rate_limiter  # noqa: E402
from app.search import reset_compat_cache  # noqa: E402
from app.database import Base, get_db  # noqa: E402
from app.main import app  # noqa: E402
from app.models import (  # noqa: E402
    Category,
    Part,
    PartCompatibility,
    StockMovement,
    Supplier,
    User,
    Vehicle,
)

test_engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

DUMMY_OWNER_PASSWORD = "TestOwnerPass!12345"
DUMMY_STAFF_PASSWORD = "TestStaffPass!12345"


@pytest.fixture(scope="session", autouse=True)
def setup_test_schema():
    """Create schema cleanly in the disposable test database."""
    current_db = urlparse(TEST_DATABASE_URL).path.lstrip("/").lower()
    assert current_db != DEV_DB_NAME and "test" in current_db
    Base.metadata.drop_all(bind=test_engine)
    Base.metadata.create_all(bind=test_engine)
    yield
    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()


@pytest.fixture(autouse=True)
def clean_tables():
    """Truncate all tables and reset rate limiter before each test for full isolation."""
    login_rate_limiter.reset()
    reset_compat_cache()
    table_names = ", ".join(f'"{t.name}"' for t in reversed(Base.metadata.sorted_tables))
    with test_engine.begin() as conn:
        conn.execute(text(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE"))
    yield
    login_rate_limiter.reset()
    reset_compat_cache()


@pytest.fixture()
def db_session():
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client():
    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture()
def owner_user(db_session):
    user = User(
        username="test_owner",
        password_hash=hash_password(DUMMY_OWNER_PASSWORD),
        role="owner",
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


@pytest.fixture()
def staff_user(db_session):
    user = User(
        username="test_staff",
        password_hash=hash_password(DUMMY_STAFF_PASSWORD),
        role="staff",
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def _login_client(username: str, password: str) -> TestClient:
    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    c = TestClient(app)
    resp = c.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, f"Login failed for {username}: {resp.text}"
    return c


@pytest.fixture()
def owner_client(owner_user):
    c = _login_client(owner_user.username, DUMMY_OWNER_PASSWORD)
    try:
        yield c
    finally:
        c.close()
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture()
def staff_client(staff_user):
    c = _login_client(staff_user.username, DUMMY_STAFF_PASSWORD)
    try:
        yield c
    finally:
        c.close()
        app.dependency_overrides.pop(get_db, None)


@pytest.fixture()
def sample_category(db_session):
    cat = Category(name="TEST Brakes", description="Test brake components")
    db_session.add(cat)
    db_session.commit()
    db_session.refresh(cat)
    return cat


@pytest.fixture()
def sample_supplier(db_session):
    sup = Supplier(
        name="TEST Supplier",
        contact_person="Test Contact",
        gstin="36ABCDE1234F1Z5",
        is_active=True,
    )
    db_session.add(sup)
    db_session.commit()
    db_session.refresh(sup)
    return sup


@pytest.fixture()
def sample_vehicle(db_session):
    veh = Vehicle(
        make="Honda",
        model="Activa",
        variant="6G",
        vehicle_type="scooter",
        fuel_type="petrol",
        year_from=2020,
        year_to=2024,
    )
    db_session.add(veh)
    db_session.commit()
    db_session.refresh(veh)
    return veh


@pytest.fixture()
def sample_part(db_session, sample_category, sample_supplier, sample_vehicle):
    part = Part(
        part_name="TEST Brake Pad",
        part_number="TST-BRK-001",
        brand="TestBrand",
        category_id=sample_category.id,
        supplier_id=sample_supplier.id,
        quantity=10,
        minimum_stock=4,
        unit="set",
        rack_location="A1",
        purchase_price="100.00",
        selling_price="160.00",
        is_active=True,
    )
    db_session.add(part)
    db_session.flush()
    db_session.add(PartCompatibility(part_id=part.id, vehicle_id=sample_vehicle.id))
    db_session.commit()
    db_session.refresh(part)
    return part
