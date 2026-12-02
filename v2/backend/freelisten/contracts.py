from __future__ import annotations

from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Source(Contract):
    id: str = Field(default_factory=lambda: str(uuid4()))
    kind: Literal["local", "bilibili"]
    page_url: str = ""
    bvid: str = ""
    cid: str = ""
    part: int = Field(default=1, ge=1)


class MediaInput(Contract):
    id: UUID = Field(default_factory=uuid4)
    title: str = Field(min_length=1, max_length=1000)
    favorite: bool = False
    artist: str = ""
    uploader: str = ""
    album: str = ""
    kind: Literal["audio", "video"] = "audio"
    duration_ms: int = Field(default=0, ge=0)
    cover_url: str = ""
    description: str = ""
    lyrics: str = ""
    lyric_offset_ms: int = 0
    sources: list[Source] = []


class PlaylistInput(Contract):
    id: UUID = Field(default_factory=uuid4)
    name: str = Field(min_length=1, max_length=200)
    items: list[UUID] = []
    entry_ids: list[UUID] = []
    base_revision: int | None = None


class PlaybackInput(Contract):
    media_id: UUID
    mode: Literal["audio", "video"] = "audio"
    quality: str = Field(default="best", max_length=100)
    request_id: str = Field(default_factory=lambda: str(uuid4()), max_length=100)


class PlayRecord(Contract):
    id: UUID = Field(default_factory=uuid4)
    media_id: UUID | None = None
    title: str
    seconds_played: float = Field(ge=0)
    position_ms: int = Field(default=0, ge=0)
    started_at: str = ""


class JobInput(Contract):
    kind: Literal["download", "convert", "scan"]
    media_id: UUID | None = None
    url: str = ""
    paths: list[str] = []
    input_path: str = ""
    output_dir: str = ""
    format: Literal["original", "mp3", "m4a", "flac", "mp4", "mkv"] = "original"
    video: bool = False
    quality: str = Field(default="best", max_length=100)

    @model_validator(mode="after")
    def valid_work(self):
        if self.kind == "scan" and not self.paths:
            raise ValueError("扫描任务需要输入路径")
        if self.kind == "convert" and (not self.input_path or self.format == "original"):
            raise ValueError("转换任务需要输入文件和目标格式")
        if self.kind == "download":
            if not self.url:
                raise ValueError("下载任务需要来源链接")
            allowed = {"original", "mp4", "mkv"} if self.video else {"original", "mp3", "m4a", "flac"}
            if self.format not in allowed:
                raise ValueError("下载类型与目标格式不匹配")
        return self


class SyncOperation(Contract):
    op_id: UUID = Field(default_factory=uuid4)
    entity: Literal["media", "playlist", "play"]
    entity_id: UUID
    action: Literal["put", "delete"] = "put"
    base_revision: int = Field(default=0, ge=0)
    payload: dict[str, Any] = {}


class PushInput(Contract):
    operations: list[SyncOperation] = Field(max_length=200)


class SyncConfiguration(Contract):
    url: str = ""
    device_token: str = ""
    enabled: bool = False
