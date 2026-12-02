from __future__ import annotations

import json
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator
from uuid import NAMESPACE_URL, uuid4, uuid5

from alembic import command
from alembic.config import Config
from sqlalchemy import JSON, Boolean, ForeignKey, Integer, String, Text, case, create_engine, event, func, or_, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from .contracts import MediaInput, PlayRecord, PlaylistInput, SyncOperation
from .errors import DomainError


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Base(DeclarativeBase):
    pass


class Entity(Base):
    __tablename__ = "entities"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    revision: Mapped[int] = mapped_column(default=0)
    deleted: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    updated_at: Mapped[str] = mapped_column(default=now)


class PlaylistItem(Base):
    __tablename__ = "playlist_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    playlist_id: Mapped[str] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)
    media_id: Mapped[str] = mapped_column(ForeignKey("entities.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)


class Location(Base):
    __tablename__ = "local_locations"
    path: Mapped[str] = mapped_column(Text, primary_key=True)
    media_id: Mapped[str] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)


class DriveArchive(Base):
    """Device-local archive journal; opaque remote IDs and file paths never enter sync."""
    __tablename__ = "drive_archives"
    media_id: Mapped[str] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), primary_key=True)
    detail: Mapped[dict] = mapped_column(JSON)


class Change(Base):
    __tablename__ = "changes"
    sequence: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    operation: Mapped[dict] = mapped_column(JSON)


class Receipt(Base):
    __tablename__ = "receipts"
    op_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    result: Mapped[dict] = mapped_column(JSON)


class Outbox(Base):
    __tablename__ = "sync_outbox"
    op_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    entity_id: Mapped[str] = mapped_column(String(36), index=True)
    operation: Mapped[dict] = mapped_column(JSON)


class LocalSetting(Base):
    __tablename__ = "local_settings"
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)


class Job(Base):
    __tablename__ = "jobs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON)
    state: Mapped[str] = mapped_column(default="queued", index=True)
    progress: Mapped[float] = mapped_column(default=0.0)
    phase: Mapped[str] = mapped_column(default="等待中")
    error: Mapped[str] = mapped_column(default="")
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[str] = mapped_column(default=now)


class AccessToken(Base):
    __tablename__ = "access_tokens"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    label: Mapped[str] = mapped_column(default="")
    expires: Mapped[int] = mapped_column(Integer)


class LegacyDownload(Base):
    __tablename__ = "legacy_downloads"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text)
    download_time: Mapped[str] = mapped_column(Text, index=True)
    url: Mapped[str] = mapped_column(Text)

    def view(self):
        return dict(id=self.id, title=self.title, status=self.status, download_time=self.download_time, url=self.url)


class Store:
    def __init__(self, path: Path, authoritative: bool = False):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path, self.authoritative = path, authoritative
        self.lock = threading.RLock()
        self.engine = create_engine(f"sqlite:///{path.as_posix()}", connect_args={"check_same_thread": False, "timeout": 20})

        @event.listens_for(self.engine, "connect")
        def configure_sqlite(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA busy_timeout=20000")

        cfg = Config()
        cfg.set_main_option("script_location", str(Path(__file__).parent / "migrations"))
        with self.engine.begin() as connection:
            cfg.attributes["connection"] = connection
            command.upgrade(cfg, "head")

    @contextmanager
    def transaction(self) -> Iterator[Session]:
        with self.lock, Session(self.engine) as session:
            session.execute(text("BEGIN IMMEDIATE"))
            try:
                yield session
                session.commit()
            except BaseException:
                session.rollback()
                raise

    def setting(self, key: str, default=None):
        with self.transaction() as s:
            row = s.get(LocalSetting, key)
            return row.value if row else default

    def set_setting(self, key: str, value):
        with self.transaction() as s:
            s.merge(LocalSetting(key=key, value=value))

    @staticmethod
    def validate(kind: str, payload: dict, entity_id: str) -> dict:
        types = {"media": MediaInput, "playlist": PlaylistInput, "play": PlayRecord}
        if kind not in types:
            raise DomainError("INVALID_ENTITY", "不支持的数据类型")
        data = types[kind].model_validate({**payload, "id": entity_id}).model_dump(mode="json")
        data.pop("base_revision", None)
        return data

    @staticmethod
    def view(row: Entity) -> dict:
        return {**row.payload, "id": row.id, "revision": row.revision, "updated_at": row.updated_at, "deleted": row.deleted}

    @staticmethod
    def playlist_entries(s: Session, payload: dict, previous: dict | None = None) -> list[str]:
        previous = previous or {}
        old = list(zip(previous.get("items", []), previous.get("entry_ids", [])))
        candidates = payload.get("entry_ids", [])
        used, result = set(), []
        for position, media_id in enumerate(payload["items"]):
            candidate = candidates[position] if position < len(candidates) else None
            # Legacy clients may reorder just the media IDs. Match old entries by media identity.
            if candidate and any(eid == candidate and mid != media_id for mid, eid in old):
                candidate = None
            if not candidate or candidate in used:
                candidate = next((eid for mid, eid in old if mid == media_id and eid not in used), str(uuid4()))
            existing = s.get(PlaylistItem, candidate)
            if existing and existing.playlist_id != payload["id"]:
                candidate = str(uuid5(NAMESPACE_URL, f"playlist-entry:{payload['id']}:{candidate}"))
            used.add(candidate)
            result.append(candidate)
        return result

    def get(self, kind: str, entity_id: str, include_deleted: bool = False) -> dict:
        with self.transaction() as s:
            row = s.get(Entity, entity_id)
            if not row or row.kind != kind or (row.deleted and not include_deleted):
                raise DomainError("NOT_FOUND", "条目不存在或已删除", 404)
            return self.view(row)

    @staticmethod
    def _collection_query(kind: str, q: str, favorite: bool | None, source: str | None, media_kind: str | None):
        query = select(Entity).where(Entity.kind == kind, Entity.deleted.is_(False))
        if favorite is not None:
            query = query.where(Entity.payload["favorite"].as_boolean() == favorite)
        if q:
            escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            query = query.where(or_(*(Entity.payload[field].as_string().like(f"%{escaped}%", escape="\\") for field in ("title", "artist", "uploader", "album"))))
        sources = func.json_each(Entity.payload, "$.sources").table_valued("value")

        def has_source(source_kind):
            return select(1).select_from(sources).where(func.json_extract(sources.c.value, "$.kind") == source_kind).exists()

        if source:
            query = query.where(has_source(source))
        if media_kind:
            match = Entity.payload["kind"].as_string() == media_kind
            # Online video also offers an audio stream in the music tab.
            query = query.where(or_(match, has_source("bilibili")) if media_kind == "audio" else match)
        return query.order_by(Entity.updated_at.desc(), Entity.id)

    def list(self, kind: str, q: str = "", offset: int = 0, limit: int = 100, favorite: bool | None = None, *, source: str | None = None, media_kind: str | None = None) -> dict:
        query = self._collection_query(kind, q, favorite, source, media_kind)
        with self.transaction() as s:
            total = s.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
            rows = s.scalars(query.offset(offset).limit(limit)).all()
            return dict(items=[self.view(r) for r in rows], total=total)

    def media_queue(self, q: str, favorite: bool | None, source: str | None, media_kind: str | None) -> list[dict]:
        query = self._collection_query("media", q, favorite, source, media_kind)
        # One ordered snapshot prevents concurrent edits from skipping or duplicating
        # rows between pages. Only the current item needs its full artwork and lyrics.
        cover = Entity.payload["cover_url"].as_string()
        compact = func.json_set(Entity.payload, "$.cover_url", case((cover.startswith("data:"), ""), else_=cover),
                                "$.lyrics", "", "$.description", "")
        with self.transaction() as s:
            return [{**json.loads(payload), "revision": revision} for payload, revision in s.execute(query.with_only_columns(compact, Entity.revision))]

    def _write(self, s: Session, op: SyncOperation, remote: bool) -> dict:
        op_id, entity_id = str(op.op_id), str(op.entity_id)
        receipt = s.get(Receipt, op_id)
        if remote and receipt:
            return receipt.result
        row = s.get(Entity, entity_id)
        if row and row.kind != op.entity:
            raise DomainError("ID_COLLISION", "条目标识与类型不匹配", 409)
        if remote and row and row.deleted and op.action == "put":
            result = {"op_id": op_id, "status": "deleted", "entity": op.entity, **self.view(row)}
            s.add(Receipt(op_id=op_id, result=result))
            return result
        conflict = remote and row and op.entity == "playlist" and not row.deleted and op.action == "put" and row.revision != op.base_revision
        original_snapshot = {"entity": op.entity, **self.view(row)} if conflict else None
        if conflict:
            entity_id = str(uuid5(NAMESPACE_URL, "freelisten-conflict:" + op_id))
            row = s.get(Entity, entity_id)
        if op.action == "put":
            payload = self.validate(op.entity, op.payload, entity_id)
            if op.entity == "playlist":
                payload["entry_ids"] = self.playlist_entries(s, payload, row.payload if row else None)
            if op.entity == "play" and row and not row.deleted and payload["seconds_played"] < row.payload["seconds_played"]:
                payload = row.payload
            if conflict:
                payload["name"] = payload["name"][:180] + "（冲突副本）"
        else:
            payload = row.payload if row else {"id": entity_id}
        if row is None:
            row = Entity(id=entity_id, kind=op.entity, payload=payload, revision=0, deleted=False)
            s.add(row)
        row.payload = payload
        row.deleted = op.action == "delete"
        row.updated_at = now()
        s.flush()
        if op.entity == "playlist":
            s.query(PlaylistItem).filter_by(playlist_id=entity_id).delete()
            if not row.deleted:
                for position, media_id in enumerate(payload["items"]):
                    media = s.get(Entity, media_id)
                    if not media or media.kind != "media":
                        raise DomainError("MISSING_MEDIA", "歌单引用了尚未导入的媒体", 409, True)
                    s.add(PlaylistItem(id=payload["entry_ids"][position], playlist_id=entity_id, media_id=media_id, position=position))
        if remote:
            change = Change(operation={})
            s.add(change)
            s.flush()
            row.revision = change.sequence
            change.operation = {"entity": op.entity, **self.view(row)}
        else:
            # Coalesce unsent edits to the same entity; the original remote revision remains the base.
            s.query(Outbox).filter_by(entity_id=entity_id).delete()
            operation = {**op.model_dump(mode="json"), "payload": payload if op.action == "put" else {}}
            s.add(Outbox(op_id=op_id, entity_id=entity_id, operation=operation))
        result = {"op_id": op_id, "status": "conflict" if conflict else "ok", "entity": op.entity, **self.view(row)}
        if original_snapshot:
            result["original"] = original_snapshot
        if remote:
            s.add(Receipt(op_id=op_id, result=result))
        return result

    def put(self, kind: str, payload: dict, base_revision: int | None = None) -> dict:
        entity_id = str(payload.get("id") or uuid4())
        with self.transaction() as s:
            old = s.get(Entity, entity_id)
            base = base_revision if base_revision is not None else old.revision if old else 0
            op = SyncOperation(entity=kind, entity_id=entity_id, payload=payload, base_revision=base)
            return self._write(s, op, self.authoritative)

    def delete(self, kind: str, entity_id: str):
        with self.transaction() as s:
            row = s.get(Entity, entity_id)
            if not row or row.kind != kind:
                raise DomainError("NOT_FOUND", "条目不存在", 404)
            return self._write(s, SyncOperation(entity=kind, entity_id=entity_id, action="delete", base_revision=row.revision), self.authoritative)

    def push(self, operations: list[SyncOperation]) -> list[dict]:
        with self.transaction() as s:
            return [self._write(s, op, True) for op in operations]

    def changes(self, cursor: int, limit: int = 200) -> dict:
        with self.transaction() as s:
            rows = s.scalars(select(Change).where(Change.sequence > cursor).order_by(Change.sequence).limit(limit)).all()
            return dict(changes=[r.operation for r in rows], cursor=rows[-1].sequence if rows else cursor, has_more=len(rows) == limit)

    def pending_count(self) -> int:
        from sqlalchemy import func
        with self.transaction() as s:
            return s.scalar(select(func.count()).select_from(Outbox))

    def pending(self, limit: int | None = None, max_bytes: int | None = None) -> list[dict]:
        from sqlalchemy import case
        with self.transaction() as s:
            query = select(Outbox).order_by(case((Outbox.operation["entity"].as_string() == "media", 0), (Outbox.operation["entity"].as_string() == "playlist", 1), else_=2))
            if limit is not None:
                query = query.limit(limit)
            result, size = [], 0
            for row in s.scalars(query):
                length = len(json.dumps(row.operation, ensure_ascii=False).encode("utf-8"))
                if result and max_bytes and size + length > max_bytes:
                    break
                result.append(row.operation)
                size += length
            return result

    def apply_remote(self, changes: list[dict], receipts: list[dict] | None = None, cursor: int | None = None):
        with self.transaction() as s:
            for receipt in receipts or []:
                pending = s.get(Outbox, receipt["op_id"])
                if pending:
                    s.delete(pending)
                    s.flush()
                    self._apply_snapshot(s, receipt)
                    if receipt.get("original"):
                        self._apply_snapshot(s, receipt["original"])
                elif receipt["status"] == "ok":
                    # An edit made during the network request replaces the sent outbox entry.
                    # Advance its base to our own acknowledged version, preserving the new edit.
                    newer = s.scalar(select(Outbox).where(Outbox.entity_id == receipt["id"]))
                    if newer:
                        newer.operation = {**newer.operation, "base_revision": receipt["revision"]}
                        row = s.get(Entity, receipt["id"])
                        if row:
                            row.revision = receipt["revision"]
            s.flush()
            for change in changes:
                pending = s.scalar(select(Outbox).where(Outbox.entity_id == change["id"]))
                if not pending:
                    self._apply_snapshot(s, change)
            if cursor is not None:
                s.merge(LocalSetting(key="sync_cursor", value=cursor))

    def _apply_snapshot(self, s: Session, data: dict):
        kind, entity_id = data["entity"], data["id"]
        old = s.get(Entity, entity_id)
        if old and old.revision >= data["revision"]:
            return
        if not old:
            old = Entity(id=entity_id, kind=kind, payload={})
            s.add(old)
        payload = {k: v for k, v in data.items() if k not in {"entity", "revision", "updated_at", "deleted", "op_id", "status", "original"}}
        if kind == "playlist":
            payload["entry_ids"] = self.playlist_entries(s, payload)
        old.payload = payload
        old.revision = data["revision"]
        old.updated_at = data["updated_at"]
        old.deleted = data["deleted"]
        s.flush()
        if kind == "playlist":
            s.query(PlaylistItem).filter_by(playlist_id=entity_id).delete()
            if not old.deleted:
                for position, mid in enumerate(payload.get("items", [])):
                    if s.get(Entity, mid):
                        s.add(PlaylistItem(id=payload["entry_ids"][position], playlist_id=entity_id, media_id=mid, position=position))

    def attach_location(self, media_id: str, path: Path):
        with self.transaction() as s:
            s.merge(Location(path=str(path.resolve()), media_id=media_id))

    def paths(self, media_id: str) -> list[str]:
        with self.transaction() as s:
            return list(s.scalars(select(Location.path).where(Location.media_id == media_id)))

    def by_path(self, path: Path) -> str | None:
        with self.transaction() as s:
            row = s.get(Location, str(path.resolve()))
            return row.media_id if row else None

    def download_history(self, offset: int, limit: int) -> dict:
        from sqlalchemy import func
        with self.transaction() as s:
            total = s.scalar(select(func.count()).select_from(LegacyDownload))
            rows = s.scalars(select(LegacyDownload).order_by(LegacyDownload.download_time.desc(), LegacyDownload.id).offset(offset).limit(limit))
            return {"items": [row.view() for row in rows], "total": total}

    def export(self, *, include_downloads: bool = True) -> dict:
        with self.transaction() as s:
            result = {kind: [] for kind in ("media", "playlist", "play")}
            for row in s.scalars(select(Entity).where(Entity.deleted.is_(False)).order_by(Entity.updated_at, Entity.id)):
                result[row.kind].append(self.view(row))
            available = {item["id"] for item in result["media"]}
            for playlist in result["playlist"]:
                positions = [i for i, mid in enumerate(playlist["items"]) if mid in available]
                playlist["items"] = [playlist["items"][i] for i in positions]
                playlist["entry_ids"] = [playlist["entry_ids"][i] for i in positions] if playlist.get("entry_ids") else []
            if include_downloads:
                result["download_history"] = [row.view() for row in s.scalars(select(LegacyDownload).order_by(LegacyDownload.id))]
            return result

    def close(self):
        self.engine.dispose()
