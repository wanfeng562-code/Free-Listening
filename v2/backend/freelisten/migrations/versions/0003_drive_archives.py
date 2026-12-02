"""Keep local archive manifests and per-account verification receipts."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "drive_archives",
        sa.Column("media_id", sa.String(36), sa.ForeignKey("entities.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("detail", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("drive_archives")
