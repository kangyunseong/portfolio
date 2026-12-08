"""Explicit migrations only; importing or starting the API never creates tables."""

from alembic import context
from sqlalchemy import create_engine

from app.core.database import Base, database_url

# 도메인 모델을 모두 불러와 Alembic 메타데이터에 등록한다.
from app.domains.auth.models import AuthSession  # noqa: F401
from app.domains.users.models import User  # noqa: F401
from app.domains.housing.models import Housing  # noqa: F401
from app.domains.content.models import HousingAttachment, HousingContent, HousingSpatial  # noqa: F401
from app.domains.content.activity_models import HousingActivityAnalysis  # noqa: F401
from app.domains.workspace.models import AnalysisRun, Bookmark, Report, SavedLayout  # noqa: F401

config = context.config


def run(connection):
    context.configure(
        connection=connection, target_metadata=Base.metadata, compare_type=True
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(
        url=database_url(), target_metadata=Base.metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()
elif config.attributes.get("connection") is not None:
    run(config.attributes["connection"])
else:
    engine = create_engine(database_url())
    with engine.connect() as connection:
        run(connection)
    engine.dispose()
