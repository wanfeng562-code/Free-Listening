from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


def default_data_dir() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local")) / "FreeListen/v2"
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "freelisten/v2"


class Settings(BaseModel):
    mode: Literal["desktop", "web"] = "desktop"
    data_dir: Path = Field(default_factory=default_data_dir)
    frontend_dir: Path | None = None
    desktop_token: str = ""
    password_hash: str = ""
    secure_cookies: bool = True
    allowed_origins: list[str] = ["http://localhost:1420", "http://127.0.0.1:1420", "tauri://localhost", "http://tauri.localhost"]
    max_concurrent: int = Field(default=3, ge=1, le=8)
    ffmpeg: str = "ffmpeg"
    ffprobe: str = "ffprobe"

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            mode=os.getenv("FREELISTEN_MODE", "desktop"),
            data_dir=Path(os.environ["FREELISTEN_DATA_DIR"]) if "FREELISTEN_DATA_DIR" in os.environ else default_data_dir(),
            frontend_dir=Path(os.environ["FREELISTEN_FRONTEND_DIR"]) if "FREELISTEN_FRONTEND_DIR" in os.environ else None,
            desktop_token=os.getenv("FREELISTEN_DESKTOP_TOKEN", ""),
            password_hash=os.getenv("FREELISTEN_PASSWORD_HASH", ""),
            secure_cookies=os.getenv("FREELISTEN_SECURE_COOKIES", "true").lower() != "false",
            ffmpeg=os.getenv("FREELISTEN_FFMPEG", "ffmpeg"),
            ffprobe=os.getenv("FREELISTEN_FFPROBE", "ffprobe"),
        )

    @property
    def capabilities(self) -> dict[str, bool]:
        desktop = self.mode == "desktop"
        return dict(local_files=desktop, downloads=desktop, conversion=desktop, video=desktop, sync=True, cloud_archive=desktop)
