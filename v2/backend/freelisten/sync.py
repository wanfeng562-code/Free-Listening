from __future__ import annotations

import threading
import time
from urllib.parse import urlparse

import httpx

from .contracts import SyncConfiguration
from .database import Store
from .errors import DomainError
from .security import Vault


class SyncClient:
    def __init__(self, store: Store, vault: Vault):
        self.store, self.vault = store, vault
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread = None
        self.status = {"state": "disabled", "last_success": None, "error": ""}

    def configure(self, spec: SyncConfiguration):
        if spec.enabled:
            parsed = urlparse(spec.url)
            loopback = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            if parsed.scheme != "https" and not (parsed.scheme == "http" and loopback):
                raise DomainError("INVALID_SYNC_URL", "云同步地址需要使用 HTTPS")
            if parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise DomainError("INVALID_SYNC_URL", "同步地址不能包含凭据或查询参数")
            if not spec.device_token and not self.vault.read().get("sync_token"):
                raise DomainError("MISSING_DEVICE_TOKEN", "请填写云端签发的设备令牌")
        previous = self.store.setting("sync_config", {})
        if previous.get("url") != spec.url.rstrip("/"):
            self.store.set_setting("sync_cursor", 0)
            # A different server needs a complete initial upload, including tombstones.
            from .contracts import SyncOperation
            from .database import Entity, Outbox
            from sqlalchemy import select
            with self.store.transaction() as s:
                for row in s.scalars(select(Entity)):
                    row.revision = 0
                    s.query(Outbox).filter_by(entity_id=row.id).delete()
                    op = SyncOperation(entity=row.kind, entity_id=row.id, action="delete" if row.deleted else "put", payload=row.payload)
                    s.add(Outbox(op_id=str(op.op_id), entity_id=row.id, operation=op.model_dump(mode="json")))
        if spec.device_token:
            self.vault.set("sync_token", spec.device_token)
        self.store.set_setting("sync_config", {"url": spec.url.rstrip("/"), "enabled": spec.enabled})

    def once(self, transport=None):
        config = self.store.setting("sync_config", {})
        if not config.get("enabled"):
            self.status = {**self.status, "state": "disabled"}
            return self.status
        if not self.lock.acquire(blocking=False):
            return self.status
        try:
            self.status = {**self.status, "state": "syncing", "error": ""}
            headers = {"Authorization": "Bearer " + self.vault.read().get("sync_token", "")}
            with httpx.Client(base_url=config["url"], headers=headers, timeout=15, transport=transport) as client:
                for _ in range(1000):
                    operations = self.store.pending(limit=200, max_bytes=8_000_000)
                    if not operations:
                        break
                    response = client.post("/api/v1/sync/push", json={"operations": operations})
                    response.raise_for_status()
                    self.store.apply_remote([], response.json()["results"])
                cursor = self.store.setting("sync_cursor", 0)
                while True:
                    response = client.get("/api/v1/sync/pull", params={"cursor": cursor})
                    response.raise_for_status()
                    data = response.json()
                    self.store.apply_remote(data["changes"], cursor=data["cursor"])
                    cursor = data["cursor"]
                    if not data["has_more"]:
                        break
            self.status = {"state": "idle", "last_success": time.time(), "error": ""}
        except (httpx.HTTPError, ValueError, KeyError, DomainError):
            self.status = {**self.status, "state": "offline", "error": "同步未完成，请检查网络、服务器地址和设备令牌；本机修改已保留"}
        finally:
            self.lock.release()
        return self.status

    def start(self):
        def loop():
            while not self.stop_event.wait(3):
                self.once()
        self.thread = threading.Thread(target=loop, daemon=True, name="freelisten-sync")
        self.thread.start()

    def close(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=20)
