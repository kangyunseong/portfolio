"""Persist image interpretation alongside the owning housing record."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "housing_activity_analyses",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "housing_id",
            sa.Uuid(),
            sa.ForeignKey("housing.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("request_id", sa.Uuid(), nullable=False),
        sa.Column("source_file_id", sa.Uuid(), nullable=False),
        sa.Column("source_sha256", sa.String(64), nullable=False),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint("housing_id", "request_id", name="activity_request_unique"),
    )
    op.create_index(
        "ix_housing_activity_analyses_housing_id",
        "housing_activity_analyses",
        ["housing_id"],
    )


def downgrade():
    op.drop_table("housing_activity_analyses")
