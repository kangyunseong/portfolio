"""Router → Service → Repository integration against disposable PostgreSQL schemas.

Set TEST_DATABASE_URL to a test database. These tests never touch public tables;
each run migrates a unique schema and each test rolls back its outer transaction.
"""

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from app import main
from app.core.database import Base
from app.domains.auth.models import AuthSession
from app.domains.users.models import User
from app.core.database import get_session
from app.domains.auth.service import PASSWORD_HASH, token_hash

BACKEND = Path(__file__).resolve().parents[2]
TEST_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not TEST_URL, reason="TEST_DATABASE_URL is required for PostgreSQL integration"
)


@pytest.fixture(scope="module")
def engine():
    url = make_url(TEST_URL)
    assert url.get_backend_name() == "postgresql", (
        "Tests require PostgreSQL, not SQLite."
    )
    url = url.set(drivername="postgresql+psycopg")
    admin = create_engine(url)
    schema = f"test_basic_{uuid4().hex}"
    with admin.begin() as connection:
        connection.execute(CreateSchema(schema))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    try:
        config = Config(str(BACKEND / "alembic.ini"))
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True))
        admin.dispose()


@pytest.fixture
def session(engine):
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(
            bind=connection,
            expire_on_commit=False,
            join_transaction_mode="create_savepoint",
        ) as session:
            yield session
        transaction.rollback()


@pytest.fixture
def client(session):
    def override_session():
        yield session

    app = main.app
    app.dependency_overrides[get_session] = override_session
    try:
        with TestClient(app, raise_server_exceptions=False) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_session, None)


def signup_data(email="member@example.com", **changes):
    return {
        "email": email,
        "name": "주택 탐색자",
        "password": "test-password-123",
        "terms_accepted": True,
        "privacy_accepted": True,
    } | changes


def register(client, email="member@example.com"):
    response = client.post("/api/auth/signup", json=signup_data(email))
    assert response.status_code == 201, response.text
    login = client.post(
        "/api/auth/login", json={"email": email, "password": "test-password-123"}
    )
    assert login.status_code == 200, login.text
    return response.json(), {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.fixture
def account(client):
    return register(client)


def housing_data(**changes):
    return {
        "title": "검증용 원룸",
        "address": "서울시 예시 주소",
        "region": "서울 강남구",
        "housing_type": "studio",
        "deposit_won": 10000000,
        "monthly_rent_won": 500000,
        "area_sqm": "24.50",
        "source_type": "demo_sample",
        "source_name": "가상 시연 자료",
    } | changes


def create_housing(client, headers, **changes):
    response = client.post(
        "/api/housing", headers=headers, json=housing_data(**changes)
    )
    assert response.status_code == 201, response.text
    return response
