from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, SecretStr

from .errors import DomainError

DriveName = Literal["quark"]


class DriveSelection(BaseModel):
    providers: list[DriveName] = Field(min_length=1, max_length=1)


class QuarkCode(BaseModel):
    code: SecretStr = Field(min_length=1, max_length=2048)


def drive_router(providers, archives):
    def desktop_access(request: Request):
        if request.state.principal != "desktop":
            raise DomainError("DESKTOP_TOKEN_REQUIRED", "网盘管理需要本机桌面授权", 403)

    router = APIRouter(prefix="/api/v1", dependencies=[Depends(desktop_access)])

    @router.get("/drives")
    def drive_status():
        return {"providers": {name: adapter.status() for name, adapter in providers.items()}}

    @router.post("/drives/quark/authorize")
    def authorize():
        return providers["quark"].auth_start()

    @router.post("/drives/quark/authorization-code")
    def authorize_quark_code(body: QuarkCode):
        return providers["quark"].auth_code(body.code.get_secret_value())

    @router.get("/drives/quark/authorize/{attempt}")
    def authorization_status(attempt: str):
        return providers["quark"].auth_poll(attempt)

    @router.get("/media/{media_id}/archive")
    def archive_status(media_id: UUID):
        return archives.status(str(media_id))

    @router.post("/media/{media_id}/archive")
    def archive(media_id: UUID, body: DriveSelection):
        return archives.archive(str(media_id), body.providers)

    @router.post("/media/{media_id}/archive/release")
    def release(media_id: UUID, body: DriveSelection):
        return archives.release(str(media_id), body.providers)

    @router.post("/media/{media_id}/archive/evict")
    def evict(media_id: UUID):
        return archives.evict(str(media_id))

    return router
