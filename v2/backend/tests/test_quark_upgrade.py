import json
import sqlite3
from uuid import uuid4

import pytest

from freelisten.contracts import MediaInput
from freelisten.database import Store
from freelisten.drive_archive import ArchiveService
from freelisten.config import Settings
from freelisten.errors import DomainError


@pytest.mark.parametrize("receipt_ok", [True, False])
def test_upgrade_old_archive_keeps_source_and_requires_fresh_readback(tmp_path, receipt_ok):
    db = tmp_path / "library.sqlite3"
    settings = Settings(data_dir=tmp_path)
    source = tmp_path / "test.mp4"
    source.write_bytes(b"original test media")

    class Drive:
        data = b""

        def status(self):
            return {"account_id": "test-account", "connected": True}

        def upload(self, path, key):
            self.data = path.read_bytes()
            return key

        def download(self, key, path):
            path.write_bytes(self.data)

    drive = Drive()
    store = Store(db)
    mid = str(uuid4())
    try:
        store.put("media", MediaInput(id=mid, title="test").model_dump(mode="json"))
        store.attach_location(mid, source)
        ArchiveService(store, settings, {"quark": drive}).archive(mid, ["quark"])
    finally:
        store.close()
    with sqlite3.connect(db) as connection:
        record = json.loads(connection.execute("select detail from drive_archives").fetchone()[0])
        record["replicas"]["retired"] = {"state": "pending", "remote_id": "old-receipt"}
        record["state"] = "pending"
        if not receipt_ok:
            record["replicas"]["quark"]["sha256"] = ""
        connection.execute("update drive_archives set detail = ?", (json.dumps(record),))
        connection.execute("update alembic_version set version_num = '0003'")

    store = Store(db)
    try:
        service = ArchiveService(store, settings, {"quark": drive})
        status = service.status(mid)
        assert status["required_providers"] == ["quark"]
        assert status["state"] == ("verified" if receipt_ok else "pending")
        assert source.read_bytes() == b"original test media"
        drive.data = b"damaged remote copy"
        with pytest.raises(DomainError):
            service.release(mid, ["quark"])
        assert source.read_bytes() == b"original test media"
    finally:
        store.close()
