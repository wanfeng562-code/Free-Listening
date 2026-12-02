from __future__ import annotations

import json
import os
import shutil
import subprocess
import base64
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

from mutagen import File as AudioFile

from .config import Settings
from .contracts import MediaInput, Source
from .database import Store
from .errors import DomainError

EXTENSIONS = {".mp3", ".m4a", ".flac", ".wav", ".aac", ".ogg", ".opus", ".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".ts"}
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".ts"}


def subprocess_options() -> dict:
    return {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


class Library:
    def __init__(self, store: Store, settings: Settings):
        self.store, self.settings = store, settings

    def probe(self, path: Path) -> dict:
        info = {}
        try:
            result = subprocess.run([self.settings.ffprobe, "-v", "quiet", "-show_format", "-show_streams", "-of", "json", str(path)], capture_output=True, timeout=30, **subprocess_options())
            info = json.loads(result.stdout) if result.returncode == 0 else {}
        except (OSError, subprocess.TimeoutExpired, ValueError):
            pass
        tags = {k.lower(): v for k, v in info.get("format", {}).get("tags", {}).items()}
        duration = float(info.get("format", {}).get("duration", 0) or 0)
        try:
            audio = AudioFile(path, easy=True)
            if audio:
                duration = getattr(audio.info, "length", duration)
                for key in ("title", "artist", "album"):
                    if audio.tags and audio.tags.get(key):
                        tags[key] = audio.tags[key][0]
        except Exception:
            pass
        cover, lyrics = "", ""
        try:
            raw = AudioFile(path)
            raw_tags = raw.tags if raw else None
            image = None
            if raw and getattr(raw, "pictures", None):
                image = raw.pictures[0].data
            elif raw_tags:
                if hasattr(raw_tags, "getall"):
                    pictures = raw_tags.getall("APIC")
                    image = pictures[0].data if pictures else None
                    text = raw_tags.getall("USLT")
                    lyrics = text[0].text if text else ""
                else:
                    images = raw_tags.get("covr", [])
                    image = bytes(images[0]) if images else None
                    for key in ("lyrics", "unsyncedlyrics", "\xa9lyr"):
                        if raw_tags.get(key):
                            lyrics = str(raw_tags[key][0]); break
            if image and len(image) <= 2_000_000:
                mime = "image/png" if image.startswith(b"\x89PNG") else "image/jpeg"
                cover = f"data:{mime};base64," + base64.b64encode(image).decode()
        except Exception:
            pass
        return dict(title=tags.get("title") or path.stem, artist=tags.get("artist", ""), album=tags.get("album", ""), duration_ms=int(duration * 1000), kind="video" if path.suffix.lower() in VIDEO_EXTENSIONS else "audio", cover_url=cover, lyrics=lyrics)

    def import_file(self, path: Path, media_id: str | None = None) -> dict:
        path = path.resolve()
        if not path.is_file() or path.suffix.lower() not in EXTENSIONS:
            raise DomainError("INVALID_FILE", "文件不存在或格式不受支持")
        existing = media_id or self.store.by_path(path)
        metadata = self.probe(path)
        if existing:
            current = self.store.get("media", existing)
            data = {k: v for k, v in current.items() if k in MediaInput.model_fields}
            # Re-scanning does not overwrite user-edited tags with filename defaults.
            data["duration_ms"] = metadata["duration_ms"] or data["duration_ms"]
            for key in ("cover_url", "lyrics"):
                if not data.get(key):
                    data[key] = metadata[key]
        else:
            data = MediaInput(**metadata).model_dump(mode="json")
        if not any(source["kind"] == "local" for source in data["sources"]):
            data["sources"].append(Source(kind="local", id=str(uuid5(NAMESPACE_URL, str(path)))).model_dump(mode="json"))
        result = self.store.put("media", data)
        self.store.attach_location(result["id"], path)
        return result

    def scan(self, paths: list[str], progress=lambda value: None) -> dict:
        files = []
        for value in paths:
            path = Path(value)
            if path.is_dir():
                files.extend(p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in EXTENSIONS)
            else:
                files.append(path)
        imported, errors = [], []
        for index, path in enumerate(dict.fromkeys(files)):
            try:
                imported.append(self.import_file(path)["id"])
            except (DomainError, OSError) as exc:
                errors.append({"file": path.name, "message": str(exc)})
            progress((index + 1) / max(len(files), 1))
        return dict(imported=imported, errors=errors)

    def availability(self, media: dict) -> dict:
        paths = self.store.paths(media["id"])
        return dict(local_available=any(Path(p).is_file() for p in paths), missing=bool(paths) and not any(Path(p).is_file() for p in paths))

    def edit_tags(self, media_id: str, data: MediaInput, write_files: bool) -> dict:
        if write_files:
            for value in self.store.paths(media_id):
                path = Path(value)
                if not path.is_file():
                    continue
                backup = self.settings.data_dir / "tag-backups" / f"{uuid4()}{path.suffix}"
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, backup)
                try:
                    audio = AudioFile(path, easy=True)
                    if audio is None:
                        raise ValueError("文件不支持标签写入")
                    if audio.tags is None:
                        audio.add_tags()
                    for key in ("title", "artist", "album"):
                        audio[key] = [getattr(data, key)]
                    audio.save()
                except Exception as exc:
                    shutil.copy2(backup, path)
                    raise DomainError("TAG_WRITE_FAILED", "标签写入失败，原文件已恢复", 422) from exc
        return self.store.put("media", data.model_dump(mode="json"))
