"""Store optional signup preferences without changing the spatial profile."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users", sa.Column("mobility_preferences", postgresql.JSONB(), nullable=True)
    )


def downgrade():
    op.drop_column("users", "mobility_preferences")
