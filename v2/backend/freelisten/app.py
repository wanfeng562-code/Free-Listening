from __future__ import annotations

import asyncio
import json
import mimetypes
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

import httpx
from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from .backup import Backup
from .config import Settings
from .contracts import JobInput, MediaInput, PlaybackInput, PlayRecord, PlaylistInput, PushInput, SyncConfiguration
from .database import AccessToken, DriveArchive, Entity, LocalSetting, Location, Store
from .diagnostics import Diagnostics
from .drive_archive import ArchiveService
from .drive_routes import drive_router
from . import __version__
from .errors import DomainError
from .jobs import JobManager
from .library import Library
from .migration import migrate_legacy
from .playback import PlaybackService, byte_range, open_cdn_stream
from .provider import Provider
from .security import Auth, Vault
from .sync import SyncClient


class LoginInput(BaseModel):
    password: str = Field(max_length=1000)


class CredentialInput(BaseModel):
    cookies: str = Field(max_length=1_000_000)


class PathInput(BaseModel):
    path: str


class DeviceInput(BaseModel):
    label: str = Field(default="桌面设备", max_length=100)


class Preferences(BaseModel):
    theme: Literal["system", "light", "dark"] = "system"
    volume: int = Field(default=80, ge=0, le=100)
    download_dir: str = ""
    max_concurrent: int = Field(default=3, ge=1, le=8)


class BatchEdit(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=500)
    artist: str | None = Field(default=None, max_length=1000)
    album: str | None = Field(default=None, max_length=1000)


def create_app(settings: Settings | None = None, provider=None, drive_providers=None) -> FastAPI:
    settings = settings or Settings.from_env()
    store = Store(settings.data_dir / "library.sqlite3", authoritative=settings.mode == "web")
    saved_preferences = store.setting("preferences", {})
    if "max_concurrent" in saved_preferences:
        settings.max_concurrent = Preferences.model_validate(saved_preferences).max_concurrent
    vault = Vault(settings.data_dir)
    provider = provider or Provider(vault)
    auth = Auth(store, settings.password_hash)
    library = Library(store, settings)
    archives = None
    if settings.mode == "desktop":
        if drive_providers is None:
            from .drive_quark import QuarkDrive
            drive_providers = {"quark": QuarkDrive(settings, vault)}
        archives = ArchiveService(store, settings, drive_providers)
    playback = PlaybackService(store, provider, settings.mode == "desktop", settings.ffprobe, archives)
    jobs = JobManager(store, settings) if settings.mode == "desktop" else None
    sync = SyncClient(store, vault) if settings.mode == "desktop" else None
    diagnostics = Diagnostics(settings.data_dir / "logs")

    @asynccontextmanager
    async def lifespan(app):
        diagnostics.start()
        try:
            if jobs:
                jobs.start()
            if sync:
                sync.start()
            yield
        finally:
            try:
                if jobs:
                    await asyncio.to_thread(jobs.close)
                if sync:
                    await asyncio.to_thread(sync.close)
                for drive in (drive_providers or {}).values():
                    if hasattr(drive, "close"):
                        await asyncio.to_thread(drive.close)
            finally:
                store.close()
                diagnostics.close()

    app = FastAPI(title="FreeListen API", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
    if archives is not None:
        app.include_router(drive_router(drive_providers, archives))
    app.state.store, app.state.provider, app.state.jobs, app.state.sync = store, provider, jobs, sync
    app.state.settings, app.state.auth = settings, auth
    app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins, allow_credentials=True, allow_methods=["GET", "POST", "PUT", "DELETE", "HEAD"], allow_headers=["Authorization", "Content-Type", "X-Request-ID"])

    @app.middleware("http")
    async def access(request: Request, call_next):
        started = time.monotonic()
        request.state.request_id = secrets.token_hex(12)
        api = request.url.path.startswith("/api/")
        public = request.url.path in {"/api/v1/health", "/api/v1/bootstrap", "/api/v1/auth/login"} or request.url.path.startswith("/api/v1/streams/")
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        desktop = bool(settings.desktop_token) and secrets.compare_digest(settings.desktop_token, token)
        principal = "desktop" if desktop else auth.check(token or request.cookies.get("freelisten_session", ""))
        request.state.principal = principal
        if api and request.method != "OPTIONS":
            if not public and not principal:
                return JSONResponse({"code": "UNAUTHORIZED", "message": "请先登录", "retryable": False, "request_id": request.state.request_id}, 401)
            origin = request.headers.get("origin")
            if request.method not in {"GET", "HEAD"} and origin and origin not in settings.allowed_origins and origin.rstrip("/") != str(request.base_url).rstrip("/"):
                return JSONResponse({"code": "INVALID_ORIGIN", "message": "请求来源不受信任", "retryable": False}, 403)
        try:
            response = await call_next(request)
        except Exception as exc:
            diagnostics.failure(request.state.request_id, exc)
            response = JSONResponse(dict(code="INTERNAL_ERROR", message="操作未完成，请使用请求编号检查诊断日志", retryable=True, request_id=request.state.request_id), 500)
        route = getattr(request.scope.get("route"), "path", "unmatched")
        diagnostics.request(request.state.request_id, request.method, route, response.status_code, (time.monotonic() - started) * 1000)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        if api:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(DomainError)
    async def domain_error(request, exc):
        return JSONResponse(dict(code=exc.code, message=exc.message, retryable=exc.retryable, request_id=request.state.request_id), exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        # Validation errors can contain input values (including passwords); never echo them.
        if request.url.path == "/api/v1/data/import":
            return JSONResponse(dict(code="INVALID_BACKUP", message="备份格式或版本不正确，请选择自由听 V2 导出的完整资料或歌单 JSON", retryable=False, request_id=request.state.request_id), 422)
        return JSONResponse(dict(code="INVALID_REQUEST", message="参数格式不正确，请检查输入", retryable=False, request_id=request.state.request_id), 422)

    @app.exception_handler(ValidationError)
    async def invalid_payload(request, exc):
        return JSONResponse(dict(code="INVALID_DATA", message="资料格式不正确", retryable=False, request_id=request.state.request_id), 422)

    def desktop_only():
        if settings.mode != "desktop":
            raise DomainError("CAPABILITY_UNAVAILABLE", "此功能仅桌面端提供", 403)

    def admin_only(request: Request):
        if request.state.principal not in {"browser", "desktop"}:
            raise DomainError("ADMIN_REQUIRED", "此操作需要在已登录的管理界面完成", 403)

    @app.get("/api/v1/health")
    def health():
        return {"status": "ok", "version": app.version}

    @app.post("/api/v1/system/shutdown")
    def shutdown(request: Request):
        desktop_only()
        if request.state.principal != "desktop":
            raise DomainError("DESKTOP_TOKEN_REQUIRED", "需要本机服务令牌", 403)
        app.state.stopping = True
        callback = getattr(app.state, "shutdown", None)
        if callback:
            callback()
        return {"ok": True}

    @app.get("/api/v1/bootstrap")
    def bootstrap(request: Request):
        return dict(mode=settings.mode, capabilities=settings.capabilities, authenticated=bool(request.state.principal), version=app.version)

    @app.post("/api/v1/auth/login")
    def login(body: LoginInput, request: Request, response: Response):
        token = auth.login(body.password, request.client.host if request.client else "unknown")
        response.set_cookie("freelisten_session", token, httponly=True, secure=settings.secure_cookies, samesite="strict", max_age=7 * 86400, path="/")
        return {"ok": True}

    @app.post("/api/v1/auth/logout")
    def logout(request: Request, response: Response):
        auth.revoke(request.cookies.get("freelisten_session", ""))
        response.delete_cookie("freelisten_session", path="/")
        return {"ok": True}

    @app.post("/api/v1/auth/devices")
    def create_device(body: DeviceInput, request: Request):
        if request.state.principal not in {"browser", "desktop"}:
            raise DomainError("BROWSER_REQUIRED", "请在已登录的管理界面签发设备令牌", 403)
        return {"token": auth.issue("device", body.label)}

    @app.get("/api/v1/auth/devices")
    def devices(request: Request):
        admin_only(request)
        from sqlalchemy import select
        with store.transaction() as s:
            return {"items": [{"id": r.digest, "label": r.label, "expires": r.expires} for r in s.scalars(select(AccessToken).where(AccessToken.kind == "device"))]}

    @app.delete("/api/v1/auth/devices/{digest}")
    def revoke_device(digest: str, request: Request):
        admin_only(request)
        with store.transaction() as s:
            row = s.get(AccessToken, digest)
            if row:
                s.delete(row)
        return {"ok": True}

    @app.get("/api/v1/search")
    def search(q: str = Query(min_length=1, max_length=300), page: int = Query(default=1, ge=1, le=1000), order: Literal["totalrank", "click", "pubdate"] = "totalrank"):
        from sqlalchemy import select
        result = provider.search(q, page, order)
        with store.transaction() as s:
            rows = s.scalars(select(Entity).where(Entity.id.in_([m["id"] for m in result["items"]]), Entity.kind == "media", Entity.deleted.is_(False)))
            known = {row.id: store.view(row) for row in rows}
        return {**result, "items": [known.get(m["id"], m) for m in result["items"]]}

    @app.get("/api/v1/inspect")
    def inspect(url: str = Query(max_length=2000)):
        return provider.inspect(url)

    def collection_filters(q: str = Query(default="", max_length=300), favorite: bool | None = None,
                           source: Literal["local", "bilibili"] | None = None, media_kind: Literal["audio", "video"] | None = None):
        return dict(q=q, favorite=favorite, source=source, media_kind=media_kind)

    def add_availability(items):
        from sqlalchemy import select
        if not archives or not items:
            return
        ids = [item["id"] for item in items]
        paths = {}
        with store.transaction() as s:
            archived = set(s.scalars(select(DriveArchive.media_id).where(
                DriveArchive.media_id.in_(ids),
                DriveArchive.detail["state"].as_string() == "released",
            )))
            for mid, path in s.execute(select(Location.media_id, Location.path).where(Location.media_id.in_(ids))):
                paths.setdefault(mid, []).append(path)
        for item in items:
            mid = item["id"]
            accessible = any(Path(p).is_file() for p in paths.get(mid, ()))
            item["availability"] = dict(local_available=accessible, missing=mid in paths and not accessible and mid not in archived,
                                        archived=mid in archived)

    @app.get("/api/v1/media")
    def media_list(offset: int = Query(default=0, ge=0), limit: int = Query(default=100, ge=1, le=500), filters: dict = Depends(collection_filters)):
        data = store.list("media", offset=offset, limit=limit, **filters)
        if archives:
            add_availability(data["items"])
        else:
            for media in data["items"]:
                media["availability"] = {"local_available": False, "missing": False}
        return data

    @app.get("/api/v1/media/queue")
    def collection_queue(filters: dict = Depends(collection_filters)):
        return {"items": store.media_queue(**filters)}

    @app.post("/api/v1/media")
    def save_media(body: MediaInput):
        return store.put("media", body.model_dump(mode="json"))

    @app.post("/api/v1/media/batch-edit")
    def batch_edit(body: BatchEdit):
        updates, failures = 0, []
        fields = body.model_dump(exclude_none=True, exclude={"ids"})
        for media_id in body.ids:
            try:
                current = store.get("media", str(media_id))
                data = {k: v for k, v in current.items() if k in MediaInput.model_fields}
                store.put("media", {**data, **fields})
                updates += 1
            except DomainError as exc:
                failures.append({"id": str(media_id), "message": exc.message})
        return {"updated": updates, "errors": failures}

    @app.get("/api/v1/library/duplicates")
    def duplicate_candidates():
        import re
        groups = {}
        for item in store.list("media", limit=100000)["items"]:
            title = re.sub(r"[\W_]+", "", item["title"]).casefold()
            key = (title, item["duration_ms"] // 2000)
            if title:
                groups.setdefault(key, []).append(item)
        return {"groups": [items for items in groups.values() if len(items) > 1], "basis": "标题和时长相近，需人工核对版本"}

    @app.get("/api/v1/media/{media_id}")
    def get_media(media_id: UUID):
        return store.get("media", str(media_id))

    @app.put("/api/v1/media/{media_id}")
    def update_media(media_id: UUID, body: MediaInput, write_files: bool = False):
        if body.id != media_id:
            raise DomainError("ID_MISMATCH", "条目标识不一致")
        if write_files:
            desktop_only()
        store.get("media", str(media_id))
        return library.edit_tags(str(media_id), body, write_files)

    @app.delete("/api/v1/media/{media_id}")
    def delete_media(media_id: UUID):
        return store.delete("media", str(media_id))

    @app.post("/api/v1/media/{media_id}/relocate")
    def relocate(media_id: UUID, body: PathInput):
        desktop_only()
        return library.import_file(Path(body.path), str(media_id))

    @app.get("/api/v1/media/{media_id}/lyrics")
    def lyrics(media_id: UUID):
        media = store.get("media", str(media_id))
        result = media.get("lyrics", "")
        if not result and settings.mode == "desktop":
            for value in store.paths(str(media_id)):
                path = Path(value).with_suffix(".lrc")
                if path.is_file() and path.stat().st_size <= 2_000_000:
                    result = path.read_text(encoding="utf-8-sig", errors="replace")
                    break
        return {"text": result, "offset_ms": media.get("lyric_offset_ms", 0)}

    @app.get("/api/v1/media/{media_id}/resume")
    def resume_position(media_id: UUID):
        from sqlalchemy import select
        with store.transaction() as s:
            row = s.scalar(select(Entity).where(Entity.kind == "play", Entity.deleted.is_(False), Entity.payload["media_id"].as_string() == str(media_id)).order_by(Entity.updated_at.desc()).limit(1))
            return {"position_ms": row.payload.get("position_ms", 0) if row else 0}

    @app.get("/api/v1/playlists")
    def playlists():
        return store.list("playlist", limit=10000)

    @app.put("/api/v1/playlists/{playlist_id}")
    def save_playlist(playlist_id: UUID, body: PlaylistInput):
        if body.id != playlist_id:
            raise DomainError("ID_MISMATCH", "歌单标识不一致")
        return store.put("playlist", body.model_dump(mode="json"), body.base_revision)

    @app.get("/api/v1/playlists/{playlist_id}/tracks")
    def playlist_tracks(playlist_id: UUID):
        from sqlalchemy import select
        playlist = store.get("playlist", str(playlist_id))
        with store.transaction() as s:
            rows = s.scalars(select(Entity).where(Entity.id.in_(playlist["items"]), Entity.kind == "media", Entity.deleted.is_(False))).all()
            lookup = {row.id: store.view(row) for row in rows}
        add_availability(list(lookup.values()))
        return {"playlist": playlist, "items": [lookup[mid] for mid in playlist["items"] if mid in lookup]}

    @app.delete("/api/v1/playlists/{playlist_id}")
    def delete_playlist(playlist_id: UUID):
        return store.delete("playlist", str(playlist_id))

    @app.get("/api/v1/playlists/{playlist_id}/export")
    def export_playlist(playlist_id: UUID):
        store.get("playlist", str(playlist_id))
        data = store.export(include_downloads=False)
        playlist = next(p for p in data["playlist"] if p["id"] == str(playlist_id))
        referenced = set(playlist["items"])
        return {"version": 2, "playlist": [playlist], "media": [m for m in data["media"] if m["id"] in referenced], "play": []}

    @app.post("/api/v1/play-records")
    def record_play(body: PlayRecord):
        if body.seconds_played < 3:
            return {"recorded": False}
        try:
            previous = store.get("play", str(body.id))
            if previous["seconds_played"] > body.seconds_played:
                return previous
        except DomainError:
            pass
        return store.put("play", body.model_dump(mode="json"))

    @app.get("/api/v1/statistics")
    def statistics():
        from sqlalchemy import case, func, select
        seconds = Entity.payload["seconds_played"].as_float()
        identity = func.coalesce(Entity.payload["media_id"].as_string(), Entity.id)
        condition = (Entity.kind == "play", Entity.deleted.is_(False))
        with store.transaction() as s:
            total = s.scalar(select(func.sum(seconds)).where(*condition)) or 0
            count = s.scalar(select(func.count()).select_from(Entity).where(*condition, seconds >= 10))
            unique = s.scalar(select(func.count(func.distinct(identity))).where(*condition))
            ranking = s.execute(select(identity.label("id"), func.max(Entity.payload["title"].as_string()).label("title"), func.sum(seconds).label("seconds"), func.sum(case((seconds >= 10, 1), else_=0)).label("count")).where(*condition).group_by(identity).order_by(func.sum(seconds).desc()).limit(10))
            top = [dict(row._mapping) for row in ranking]
            recent = [store.view(row) for row in s.scalars(select(Entity).where(*condition).order_by(Entity.updated_at.desc()).limit(50))]
            return dict(total_seconds=total, total_plays=count, unique_media=unique, top=top, recent=recent)

    @app.post("/api/v1/playback-sessions")
    def create_playback(body: PlaybackInput, request: Request):
        if body.mode == "video":
            desktop_only()
        return playback.create(str(body.media_id), body.mode, body.quality, body.request_id, str(request.base_url).rstrip("/"))

    @app.head("/api/v1/streams/{session_id}/{index}", operation_id="head_media_stream")
    @app.get("/api/v1/streams/{session_id}/{index}", operation_id="get_media_stream")
    async def stream_media(session_id: str, index: int, request: Request, ticket: str = ""):
        item = playback.stream(session_id, index, ticket)
        if "path" in item:
            path = Path(item["path"])
            if not path.is_file():
                raise DomainError("LOCAL_UNAVAILABLE", "文件已移动或删除", 404)
            size = path.stat().st_size
            try:
                start, end, status = byte_range(request.headers.get("range"), size)
            except DomainError:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            length = end - start + 1 if size else 0
            headers = {"Accept-Ranges": "bytes", "Content-Length": str(length), "Content-Type": mimetypes.guess_type(path.name)[0] or "application/octet-stream"}
            if status == 206:
                headers["Content-Range"] = f"bytes {start}-{end}/{size}"
            if request.method == "HEAD":
                return Response(status_code=status, headers=headers)

            def chunks():
                with path.open("rb") as file:
                    file.seek(start)
                    remaining = length
                    while remaining:
                        data = file.read(min(256 * 1024, remaining))
                        if not data:
                            break
                        remaining -= len(data)
                        yield data
            return StreamingResponse(chunks(), status_code=status, headers=headers)
        client = httpx.AsyncClient(timeout=httpx.Timeout(60, connect=15), follow_redirects=False)
        headers = {k: v for k, v in item["headers"].items() if k.lower() in {"referer", "user-agent", "origin", "cookie", "accept"}}
        if "range" in request.headers:
            headers["Range"] = request.headers["range"]
        try:
            upstream = await open_cdn_stream(client, item, request.method, headers)
            response_headers = {k: v for k, v in upstream.headers.items() if k.lower() in {"content-length", "content-type", "content-range", "accept-ranges", "etag", "last-modified"}}
            if request.method == "HEAD":
                await upstream.aclose()
                await client.aclose()
                return Response(status_code=upstream.status_code, headers=response_headers)

            async def chunks():
                try:
                    async for chunk in upstream.aiter_raw():
                        yield chunk
                finally:
                    await upstream.aclose()
                    await client.aclose()
            return StreamingResponse(chunks(), status_code=upstream.status_code, headers=response_headers)
        except BaseException:
            await client.aclose()
            raise

    @app.get("/api/v1/jobs")
    def list_jobs():
        desktop_only()
        return {"items": jobs.list()}

    @app.post("/api/v1/jobs")
    def create_job(body: JobInput):
        desktop_only()
        return jobs.create(body)

    @app.post("/api/v1/jobs/{job_id}/{action}")
    def job_action(job_id: UUID, action: Literal["pause", "resume", "cancel", "retry"]):
        desktop_only()
        return jobs.action(str(job_id), action)

    @app.get("/api/v1/events")
    async def events(request: Request):
        desktop_only()

        async def stream():
            previous = ""
            while not getattr(app.state, "stopping", False) and not await request.is_disconnected():
                current = json.dumps({"jobs": jobs.list(), "sync": sync.status}, ensure_ascii=False)
                if current != previous:
                    yield f"event: state\ndata: {current}\n\n"
                    previous = current
                else:
                    yield ": keepalive\n\n"
                await asyncio.sleep(1)
        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.get("/api/v1/credentials")
    def credentials(request: Request):
        admin_only(request)
        return {"configured": bool(vault.read().get("bilibili"))}

    @app.put("/api/v1/credentials")
    def set_credentials(body: CredentialInput, request: Request):
        admin_only(request)
        previous = vault.read().get("bilibili", "")
        vault.set("bilibili", body.cookies)
        try:
            provider.cookies()
        except DomainError:
            vault.set("bilibili", previous)
            raise
        return {"configured": bool(body.cookies)}

    @app.post("/api/v1/credentials/test")
    def test_credentials(request: Request):
        admin_only(request)
        return provider.account()

    @app.get("/api/v1/preferences")
    def preferences():
        return store.setting("preferences", Preferences().model_dump())

    @app.put("/api/v1/preferences")
    def save_preferences(body: Preferences):
        store.set_setting("preferences", body.model_dump())
        settings.max_concurrent = body.max_concurrent
        return body

    @app.get("/api/v1/sync/status")
    def sync_status():
        return {**(sync.status if sync else {"state": "server"}), "configuration": store.setting("sync_config", {}), "pending": store.pending_count() if sync else 0}

    @app.put("/api/v1/sync/configuration")
    def configure_sync(body: SyncConfiguration):
        desktop_only()
        sync.configure(body)
        return sync_status()

    @app.post("/api/v1/sync/run")
    def sync_now():
        desktop_only()
        return sync.once()

    @app.post("/api/v1/sync/push")
    def sync_push(body: PushInput):
        if settings.mode != "web":
            raise DomainError("SERVER_REQUIRED", "同步操作需要发送到私有云端", 403)
        return {"results": store.push(body.operations)}

    @app.get("/api/v1/sync/pull")
    def sync_pull(cursor: int = Query(default=0, ge=0)):
        if settings.mode != "web":
            raise DomainError("SERVER_REQUIRED", "当前运行模式不是同步服务器", 403)
        return store.changes(cursor)

    @app.get("/api/v1/data/export")
    def export_data():
        return {"version": 2, **store.export()}

    @app.post("/api/v1/data/import")
    def import_data(body: Backup):
        return body.restore(store)

    @app.get("/api/v1/data/download-history")
    def download_history(offset: int = Query(default=0, ge=0), limit: int = Query(default=100, ge=1, le=500)):
        desktop_only()
        return store.download_history(offset, limit)

    @app.post("/api/v1/data/migrate-v1")
    def migrate_v1(body: PathInput):
        desktop_only()
        return migrate_legacy(Path(body.path), store)

    frontend = settings.frontend_dir
    if frontend and frontend.is_dir():
        assets = frontend / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/{path:path}")
        def spa(path: str):
            if path.startswith("api/"):
                raise DomainError("NOT_FOUND", "接口不存在", 404)
            file = (frontend / path).resolve()
            if file.is_relative_to(frontend.resolve()) and file.is_file():
                return FileResponse(file)
            return FileResponse(frontend / "index.html")
    return app
