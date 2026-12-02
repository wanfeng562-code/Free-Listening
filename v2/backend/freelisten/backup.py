from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import Field, field_validator, model_validator

from .contracts import Contract, MediaInput, PlaylistInput, PlayRecord, Source, SyncOperation
from .database import Entity, LegacyDownload, PlaylistItem, Store
from .errors import DomainError
from .provider import normalize_url


class Snapshot(Contract):
    id: UUID
    revision: int = Field(default=0, ge=0)
    updated_at: str = ""
    deleted: Literal[False] = False

    def content(self):
        return self.model_dump(mode="json", exclude={"revision", "updated_at", "deleted", "base_revision"})


class SavedSource(Source):
    id: str = Field(min_length=1)


class SavedMedia(Snapshot, MediaInput):
    sources: list[SavedSource] = Field(default_factory=list)


class SavedPlaylist(Snapshot, PlaylistInput):
    pass


class SavedPlay(Snapshot, PlayRecord):
    pass


class SavedDownload(Contract):
    id: UUID
    title: str
    status: str
    download_time: str
    url: str = ""

    @field_validator("url")
    @classmethod
    def canonical_page(cls, url):
        if not url:
            return ""
        try:
            return normalize_url(url)
        except (DomainError, ValueError) as exc:
            raise ValueError("下载来源链接无效") from exc


class Backup(Contract):
    version: Literal[2]
    media: list[SavedMedia]
    playlist: list[SavedPlaylist]
    play: list[SavedPlay]
    download_history: list[SavedDownload] = Field(default_factory=list)

    @field_validator("version", mode="before")
    @classmethod
    def supported_version(cls, value):
        if type(value) is not int or value != 2:
            raise ValueError("仅支持版本 2 的备份")
        return value

    @model_validator(mode="after")
    def validate_references(self):
        identifiers = [row.id for rows in (self.media, self.playlist, self.play, self.download_history) for row in rows]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError("资料 ID 重复")
        available = {item.id for item in self.media}
        entry_ids = set()
        for playlist in self.playlist:
            if not available.issuperset(playlist.items):
                raise ValueError("歌单引用了备份中缺失的媒体")
            if playlist.entry_ids and len(playlist.entry_ids) != len(playlist.items):
                raise ValueError("歌单条目 ID 数量不匹配")
            for entry_id in playlist.entry_ids:
                if entry_id in entry_ids:
                    raise ValueError("歌单条目 ID 重复")
                entry_ids.add(entry_id)
        return self

    def restore(self, store: Store) -> dict:
        imported = skipped = 0
        with store.transaction() as session:
            for kind, rows in (("media", self.media), ("playlist", self.playlist), ("play", self.play)):
                for item in rows:
                    entity_id = str(item.id)
                    data = item.content()
                    previous = session.get(Entity, entity_id)
                    if previous:
                        if previous.kind != kind or previous.deleted:
                            raise DomainError("BACKUP_ID_CONFLICT", "备份与本库的条目类型或删除记录冲突，可在空库恢复这份备份", 409)
                        if kind == "playlist" and not data["entry_ids"]:
                            data["entry_ids"] = store.playlist_entries(session, data, previous.payload)
                        if data == previous.payload or (kind == "play" and data["seconds_played"] < previous.payload["seconds_played"]):
                            skipped += 1
                            continue
                    if kind == "playlist":
                        for entry_id, media_id in zip(data["entry_ids"], data["items"]):
                            entry = session.get(PlaylistItem, entry_id)
                            if entry and (entry.playlist_id != entity_id or entry.media_id != media_id):
                                raise DomainError("BACKUP_ENTRY_CONFLICT", "歌单条目 ID 与本库记录冲突，可在空库恢复这份备份", 409)
                    op = SyncOperation(entity=kind, entity_id=item.id, payload=data, base_revision=previous.revision if previous else 0)
                    store._write(session, op, store.authoritative)
                    imported += 1
            for item in self.download_history:
                data = item.model_dump(mode="json")
                previous = session.get(LegacyDownload, data["id"])
                if previous and previous.view() == data:
                    skipped += 1
                else:
                    session.merge(LegacyDownload(**data))
                    imported += 1
        return {"imported": imported, "skipped": skipped}
