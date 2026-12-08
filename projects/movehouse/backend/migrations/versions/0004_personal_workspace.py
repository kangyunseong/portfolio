"""Persist bookmarks, private layouts, server analysis runs and report snapshots."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def owner():
    return sa.Column(
        "owner_id",
        sa.Uuid(),
        sa.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )


def housing(archive=False):
    return sa.Column(
        "housing_id",
        sa.Uuid(),
        sa.ForeignKey("housing.id", ondelete="SET NULL" if archive else "CASCADE"),
        nullable=archive,
    )


def created():
    return sa.Column(
        "created_at",
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        nullable=False,
    )


def upgrade():
    op.create_table(
        "housing_bookmarks",
        owner(),
        housing(),
        created(),
        sa.PrimaryKeyConstraint("owner_id", "housing_id"),
    )
    op.create_table(
        "saved_layouts",
        owner(),
        housing(),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("spatial_revision", sa.Integer(), nullable=False),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("owner_id", "housing_id"),
        sa.CheckConstraint(
            "revision > 0 AND spatial_revision > 0",
            name="saved_layout_revision_positive",
        ),
    )
    op.create_table(
        "analysis_runs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        owner(),
        housing(archive=True),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("source", postgresql.JSONB(), nullable=False),
        sa.Column("analysis", postgresql.JSONB(), nullable=False),
        sa.Column("optimization", postgresql.JSONB(), nullable=True),
        created(),
    )
    op.create_table(
        "housing_reports",
        sa.Column("id", sa.Uuid(), primary_key=True),
        owner(),
        housing(archive=True),
        sa.Column("source_hash", sa.String(64), nullable=False),
        sa.Column("data", postgresql.JSONB(), nullable=False),
        sa.Column("checks", postgresql.JSONB(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        created(),
        sa.CheckConstraint("revision > 0", name="report_revision_positive"),
    )
    for table in ("analysis_runs", "housing_reports"):
        for field in ("owner_id", "housing_id"):
            op.create_index(f"ix_{table}_{field}", table, [field])


def downgrade():
    for table in (
        "housing_reports",
        "analysis_runs",
        "saved_layouts",
        "housing_bookmarks",
    ):
        op.drop_table(table)
