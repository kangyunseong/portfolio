import os
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Session

from .errors import ServiceError


class Base(DeclarativeBase):
    """계정·인증·매물 모델이 공유하는 SQLAlchemy 메타데이터."""

    pass


def database_url():
    value = os.getenv("DATABASE_URL")
    if not value:
        raise ServiceError(503, "database_not_configured", "DATABASE_URL is required.")
    try:
        url = make_url(value)
    except Exception as error:
        raise ServiceError(
            503, "database_not_configured", "DATABASE_URL must be a PostgreSQL URL."
        ) from error
    if url.drivername not in {"postgresql", "postgresql+psycopg"}:
        raise ServiceError(
            503, "database_not_configured", "DATABASE_URL must use PostgreSQL."
        )
    return url.set(drivername="postgresql+psycopg")


@lru_cache
def get_engine() -> Engine:
    # Lazy connection: health/docs remain available without database credentials.
    return create_engine(
        database_url(), pool_pre_ping=True, connect_args={"connect_timeout": 5}
    )


def get_session():
    with Session(get_engine(), expire_on_commit=False) as session:
        yield session
