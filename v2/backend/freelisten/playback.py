from __future__ import annotations

import mimetypes
import json
import re
import secrets
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from .database import Store
from .errors import DomainError
from .contracts import MediaInput
from .library import subprocess_options
from .provider import Provider, trusted_stream


@dataclass
class PlaybackSession:
    id: str
    ticket: str
    expires: float
    streams: list[dict]
    request_id: str


def byte_range(header: str | None, size: int) -> tuple[int, int, int]:
    if not header:
        return 0, max(size - 1, 0), 200
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
    if not match or not any(match.groups()) or size == 0:
        raise DomainError("INVALID_RANGE", "请求范围无效", 416)
    left, right = match.groups()
    if not left:
        start, end = max(0, size - int(right)), size - 1
    else:
        start, end = int(left), min(int(right), size - 1) if right else size - 1
    if start >= size or start > end:
        raise DomainError("INVALID_RANGE", "请求范围超出文件大小", 416)
    return start, end, 206


async def open_cdn_stream(client: httpx.AsyncClient, item: dict, method: str, headers: dict) -> httpx.Response:
    primary = item["url"]
    candidates = list(dict.fromkeys([item.get("last_good_url", primary), primary, *item.get("backup_urls", [])]))
    error = DomainError("UNTRUSTED_STREAM", "没有可用的受信任媒体来源", 502)
    for candidate in candidates:
        target = candidate
        try:
            for _ in range(4):
                if not trusted_stream(target):
                    error = DomainError("UNTRUSTED_STREAM", "媒体来源不受支持", 502)
                    break
                cdn_headers = headers
                if httpx.URL(target).host != httpx.URL(primary).host:
                    cdn_headers = {k: v for k, v in headers.items() if k.lower() != "cookie"}
                response = await client.send(client.build_request(method, target, headers=cdn_headers), stream=True)
                if response.is_redirect:
                    try:
                        target = str(response.url.join(response.headers.get("location", "")))
                    finally:
                        await response.aclose()
                    continue
                if response.status_code == 416 or (response.is_success and "text/html" not in response.headers.get("content-type", "").lower()):
                    item["last_good_url"] = candidate
                    return response
                await response.aclose()
                if response.status_code in (401, 403, 410):
                    error = DomainError("PLAYBACK_EXPIRED", "媒体地址已失效，请重新解析", 401, True)
                else:
                    error = DomainError("SOURCE_NETWORK", "媒体节点暂时不可用，请稍后重试", 502, True)
                break
            else:
                error = DomainError("STREAM_REDIRECT", "媒体重定向次数过多", 502)
        except (httpx.HTTPError, httpx.InvalidURL, ValueError):
            error = DomainError("SOURCE_NETWORK", "无法连接媒体节点，请稍后重试", 502, True)
    raise error


class PlaybackService:
    def __init__(self, store: Store, provider: Provider, desktop: bool, ffprobe: str = "ffprobe", archives=None):
        self.store, self.provider, self.desktop = store, provider, desktop
        self.ffprobe = ffprobe
        self.archives = archives
        self.sessions: dict[str, PlaybackSession] = {}
        self.lock = threading.Lock()

    def create(self, media_id: str, mode: str, quality: str, request_id: str, origin: str) -> dict:
        media = self.store.get("media", media_id)
        streams, chapters, formats = [], [], []
        online = next((source for source in media.get("sources", []) if source["kind"] == "bilibili"), None)
        if self.desktop:
            path = next((Path(value) for value in self.store.paths(media_id) if Path(value).is_file()), None)
            if path is None and self.archives is not None:
                try:
                    path = self.archives.restore(media_id)
                except DomainError:
                    if not online:
                        raise
            if path is not None:
                streams = [dict(path=str(path), kind="video" if mode == "video" and media["kind"] == "video" else "audio")]
                if mode == "video":
                    try:
                        output = subprocess.run([self.ffprobe, "-v", "quiet", "-show_chapters", "-of", "json", str(path)], capture_output=True, timeout=10, **subprocess_options())
                        chapters = [dict(title=c.get("tags", {}).get("title", "章节"), start_ms=int(float(c["start_time"]) * 1000)) for c in json.loads(output.stdout).get("chapters", [])]
                    except (OSError, subprocess.TimeoutExpired, ValueError, KeyError):
                        pass
        if not streams:
            if not online:
                raise DomainError("LOCAL_UNAVAILABLE", "文件在本设备上不可用，请重新定位文件", 404)
            resolved = self.provider.extract(online["page_url"], mode, quality)
            streams, chapters, formats = resolved["streams"], resolved["chapters"], resolved["formats"]
            if resolved.get("cid"):
                # Preserve any edits made while resolving the network request.
                current = self.store.get("media", media_id)
                payload = {k: v for k, v in current.items() if k in MediaInput.model_fields}
                changed = False
                for source in payload["sources"]:
                    if source["id"] == online["id"] and source.get("cid") != resolved["cid"]:
                        source["cid"] = resolved["cid"]
                        changed = True
                if changed:
                    media = self.store.put("media", payload)
        session_id, ticket = secrets.token_urlsafe(24), secrets.token_urlsafe(32)
        session = PlaybackSession(session_id, ticket, time.monotonic() + 1800, streams, request_id)
        with self.lock:
            self.sessions = {key: value for key, value in self.sessions.items() if value.expires > time.monotonic()}
            if len(self.sessions) >= 30:
                self.sessions.pop(next(iter(self.sessions)))
            self.sessions[session_id] = session
        return dict(
            id=session_id, request_id=request_id, duration_ms=media["duration_ms"], chapters=chapters, formats=formats,
            title=media["title"], artist=media.get("artist") or media.get("uploader", ""),
            streams=[dict(kind=stream["kind"], url=f"{origin}/api/v1/streams/{session_id}/{index}?ticket={ticket}") for index, stream in enumerate(streams)],
        )

    def stream(self, session_id: str, index: int, ticket: str) -> dict:
        with self.lock:
            session = self.sessions.get(session_id)
            if not session or session.expires < time.monotonic() or not secrets.compare_digest(session.ticket, ticket) or not 0 <= index < len(session.streams):
                raise DomainError("PLAYBACK_EXPIRED", "播放会话已过期，请重新加载", 401, True)
            return session.streams[index]
