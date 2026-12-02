"""Retain Quark as the only active archive destination."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    db = op.get_bind()
    archives = sa.table("drive_archives", sa.column("media_id", sa.String), sa.column("detail", sa.JSON))
    for mid, record in db.execute(sa.select(archives.c.media_id, archives.c.detail)).all():
        replicas = record["replicas"]
        removed = {name: item for name, item in replicas.items() if name != "quark"}
        if not removed:
            continue
        # Keep historical remote identifiers for manual recovery. Only active
        # receipts participate in playback, release and future uploads.
        record["retired_replicas"] = removed
        quark = replicas.get("quark")
        record["replicas"] = {"quark": quark} if quark else {}
        verified = bool(quark and quark.get("state") == "verified" and quark.get("remote_id")
                        and quark.get("account_id") and quark.get("sha256") == record["sha256"]
                        and quark.get("bytes") == record["bytes"])
        if quark and not verified:
            quark["state"] = "pending"
        if verified:
            record["state"] = "released" if record["state"] == "released" else "verified"
        else:
            record["state"] = "pending"
        db.execute(archives.update().where(archives.c.media_id == mid).values(detail=record))


def downgrade():
    raise RuntimeError("请使用升级前的桌面数据库副本回退归档资料")
