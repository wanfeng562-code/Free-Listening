"""Initial isolated V2 schema. This revision is independent of future ORM changes."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("entities", sa.Column("id", sa.String(36), primary_key=True), sa.Column("kind", sa.String(20), nullable=False), sa.Column("payload", sa.JSON, nullable=False), sa.Column("revision", sa.Integer, nullable=False), sa.Column("deleted", sa.Boolean, nullable=False), sa.Column("updated_at", sa.String, nullable=False))
    op.create_index("ix_entities_kind", "entities", ["kind"])
    op.create_index("ix_entities_deleted", "entities", ["deleted"])
    op.create_table("playlist_items", sa.Column("id", sa.String(36), primary_key=True), sa.Column("playlist_id", sa.String(36), sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False), sa.Column("media_id", sa.String(36), sa.ForeignKey("entities.id"), nullable=False), sa.Column("position", sa.Integer, nullable=False))
    op.create_index("ix_playlist_items_playlist_id", "playlist_items", ["playlist_id"])
    op.create_index("ix_playlist_items_media_id", "playlist_items", ["media_id"])
    op.create_table("local_locations", sa.Column("path", sa.Text, primary_key=True), sa.Column("media_id", sa.String(36), sa.ForeignKey("entities.id", ondelete="CASCADE"), nullable=False))
    op.create_index("ix_local_locations_media_id", "local_locations", ["media_id"])
    op.create_table("changes", sa.Column("sequence", sa.Integer, primary_key=True, autoincrement=True), sa.Column("operation", sa.JSON, nullable=False))
    op.create_table("receipts", sa.Column("op_id", sa.String(36), primary_key=True), sa.Column("result", sa.JSON, nullable=False))
    op.create_table("sync_outbox", sa.Column("op_id", sa.String(36), primary_key=True), sa.Column("entity_id", sa.String(36), nullable=False), sa.Column("operation", sa.JSON, nullable=False))
    op.create_index("ix_sync_outbox_entity_id", "sync_outbox", ["entity_id"])
    op.create_table("local_settings", sa.Column("key", sa.String(100), primary_key=True), sa.Column("value", sa.JSON, nullable=False))
    op.create_table("jobs", sa.Column("id", sa.String(36), primary_key=True), sa.Column("payload", sa.JSON, nullable=False), sa.Column("state", sa.String, nullable=False), sa.Column("progress", sa.Float, nullable=False), sa.Column("phase", sa.String, nullable=False), sa.Column("error", sa.String, nullable=False), sa.Column("result", sa.JSON, nullable=False), sa.Column("created_at", sa.String, nullable=False))
    op.create_index("ix_jobs_state", "jobs", ["state"])
    op.create_table("access_tokens", sa.Column("digest", sa.String(64), primary_key=True), sa.Column("kind", sa.String(20), nullable=False), sa.Column("label", sa.String, nullable=False), sa.Column("expires", sa.Integer, nullable=False))


def downgrade():
    for table in ("access_tokens", "jobs", "local_settings", "sync_outbox", "receipts", "changes", "local_locations", "playlist_items", "entities"):
        op.drop_table(table)
