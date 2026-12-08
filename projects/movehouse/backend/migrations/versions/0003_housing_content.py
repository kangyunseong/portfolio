"""Add housing content, spatial documents and disk attachment metadata."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    for table, constraint in (
        ("housing_content", "content_revision_positive"),
        ("housing_spatial", "spatial_revision_positive"),
    ):
        op.create_table(
            table,
            sa.Column(
                "housing_id",
                sa.Uuid(),
                sa.ForeignKey("housing.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("data", postgresql.JSONB(), nullable=False),
            sa.Column(
                "updated_at",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.CheckConstraint("revision > 0", name=constraint),
        )
    op.create_table(
        "housing_attachments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "housing_id",
            sa.Uuid(),
            sa.ForeignKey("housing.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint("size_bytes > 0", name="attachment_size_positive"),
    )
    op.create_index(
        "ix_housing_attachments_housing_id", "housing_attachments", ["housing_id"]
    )


def downgrade():
    op.drop_table("housing_attachments")
    op.drop_table("housing_spatial")
    op.drop_table("housing_content")
