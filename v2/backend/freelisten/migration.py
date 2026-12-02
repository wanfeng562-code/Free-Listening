from __future__ import annotations

import json
import math
import shutil
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from uuid import NAMESPACE_URL, uuid5

from .contracts import MediaInput, PlayRecord, PlaylistInput, Source, SyncOperation
from .database import Entity, LegacyDownload, Location, Store
from .errors import DomainError
from .provider import normalize_url


def _page(value: str) -> str:
    if not value:
        return ""
    try:
        return normalize_url(value)
    except (DomainError, ValueError):
        return ""


def _legacy_source(row):
    raw = row.get("source_url") or row.get("page_url") or ""
    try:
        parsed = urlparse(raw)
        if parsed.scheme == "http":
            parsed = parsed._replace(scheme="https")
        part = parse_qs(parsed.query, keep_blank_values=True).get("p", ["1"])[0]
        valid_part = part.isascii() and part.isdecimal() and int(part) >= 1
        value = parsed.geturl() if valid_part else parsed._replace(query="").geturl()
        page = _page(value)
        issue = bool(raw) and (not valid_part or not page)
    except ValueError:
        page, issue = "", True
    return page or _page(row.get("bvid") or ""), issue


def _cover(value: str) -> str:
    if not value:
        return ""
    if value.startswith("//"):
        value = "https:" + value
    try:
        url = urlparse(value)
        if url.scheme in {"http", "https"} and url.hostname and not (url.username or url.password):
            return url._replace(query="", fragment="").geturl()
    except ValueError:
        pass
    return ""


def _snapshot(root: Path, source: Path, backup: Path):
    destination = backup / "v1.sqlite3"
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
        with closing(sqlite3.connect(destination)) as copy:
            original.backup(copy)
    config = root / "config/settings.json"
    if config.is_file():
        settings = json.loads(config.read_text(encoding="utf-8-sig"))
        safe = {k: settings[k] for k in ("download", "player", "ui", "search") if k in settings}
        (backup / "settings.json").write_text(json.dumps(safe, ensure_ascii=False, indent=2), encoding="utf-8")
    if (root / "metadata").is_dir():
        shutil.copytree(root / "metadata", backup / "metadata")
    return destination


def migrate_legacy(root: Path, store: Store) -> dict:
    root = root.resolve()
    path = root / "data/media_library.db"
    if not path.is_file():
        raise DomainError("LEGACY_NOT_FOUND", "目录中没有找到 V1 数据库", 404)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%f")
    backup = store.path.parent / "backups" / stamp
    backup.mkdir(parents=True)
    snapshot = _snapshot(root, path, backup)
    tables = ("media_assets", "online_media", "playlist_items", "playlists", "play_history", "download_history")
    with closing(sqlite3.connect(snapshot.as_uri() + "?mode=ro&immutable=1", uri=True)) as legacy:
        legacy.row_factory = sqlite3.Row
        present = {r[0] for r in legacy.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not present.intersection(set(tables) - {"playlist_items"}):
            raise DomainError("INVALID_LEGACY_DATABASE", "数据库中没有可识别的 V1 资料表", 422)
        rows = {table: [dict(r) for r in legacy.execute(f'SELECT * FROM "{table}" ORDER BY id')] if table in present else [] for table in tables}

    # Keep IDs compatible with prior migrations from this V1 root. The persisted
    # UUID scopes each record to its source, unlike the old global per-row flags.
    namespace = str(uuid5(NAMESPACE_URL, str(path)))

    def identity(table, key):
        return str(uuid5(NAMESPACE_URL, f"{namespace}:{table}:{key}"))

    mapping, anomalies = {}, []
    counts = {table: {"imported": 0, "skipped": 0} for table in tables if table != "playlist_items"}

    def seconds(value, table, row):
        try:
            result = sum(float(n) * 60 ** i for i, n in enumerate(reversed(str(value or 0).split(":"))))
            if not math.isfinite(result) or result < 0:
                raise ValueError()
            return result
        except (TypeError, ValueError, OverflowError):
            anomalies.append({"table": table, "record": row, "reason": "时长无效，保留原始信息并暂设为 0"})
            return 0

    with store.transaction() as session:
        def new_id(table, row):
            key = row["id"]
            entity_id = identity(table, key)
            mapping[f"{table}:{key}"] = entity_id
            model = LegacyDownload if table == "download_history" else Entity
            if session.get(model, entity_id):
                counts[table]["skipped"] += 1
                return None
            counts[table]["imported"] += 1
            return entity_id

        def write(kind, item):
            op = SyncOperation(entity=kind, entity_id=item.id, payload=item.model_dump(mode="json"))
            store._write(session, op, store.authoritative)

        for table in ("media_assets", "online_media"):
            for row in rows[table]:
                entity_id = new_id(table, row)
                if not entity_id:
                    continue
                sources = []
                if table == "media_assets":
                    sources.append(Source(kind="local", id=identity("local-source", row["id"])))
                page, issue = _legacy_source(row)
                if page:
                    parsed = urlparse(page)
                    part = int(parse_qs(parsed.query).get("p", ["1"])[0])
                    identifier = parsed.path.rstrip("/").split("/")[-1]
                    sources.append(Source(kind="bilibili", id=identity(table + "-online-source", row["id"]), page_url=page,
                                          bvid=identifier if identifier.startswith("BV") else "", part=part))
                if issue:
                    anomalies.append({"table": table, "record": row, "reason": "来源链接或分 P 无效，原始信息已备份"})
                fmt = (row.get("format") or "").lower().lstrip(".")
                media = MediaInput(
                    id=entity_id, favorite=table == "online_media", title=row.get("title") or "未命名",
                    artist=row.get("artist") or "", uploader=row.get("author") or "", album=row.get("album") or "",
                    duration_ms=int(seconds(row.get("duration"), table, row) * 1000),
                    kind="video" if fmt in {"mp4", "mkv", "webm", "avi", "mov", "m4v", "flv", "wmv", "ts"} or table == "online_media" else "audio",
                    cover_url=_cover(row.get("thumbnail_url") or ""), description=row.get("description") or "", sources=sources,
                )
                write("media", media)
                if table == "media_assets" and row.get("file_path"):
                    local_path = str((root / row["file_path"]).resolve())
                    existing = session.get(Location, local_path)
                    if existing and existing.media_id != entity_id:
                        anomalies.append({"table": table, "record": row, "reason": "本地路径已关联另一条媒体，保留原关联"})
                    else:
                        session.merge(Location(path=local_path, media_id=entity_id))

        entries = defaultdict(list)
        for item in sorted(rows["playlist_items"], key=lambda i: (i.get("position", 0), i["id"])):
            entries[item["playlist_id"]].append(item)
        for row in rows["playlists"]:
            playlist_id = new_id("playlists", row)
            if not playlist_id:
                continue
            items, entry_ids = [], []
            for item in entries[row["id"]]:
                key = f"online_media:{item['online_media_id']}" if item.get("online_media_id") else f"media_assets:{item.get('media_id')}"
                if key in mapping:
                    items.append(mapping[key])
                    entry_ids.append(identity("playlist_items", item["id"]))
                else:
                    anomalies.append({"playlist_id": row["id"], "item": item, "reason": "原媒体关联不存在"})
            write("playlist", PlaylistInput(id=playlist_id, name=row["name"], items=items, entry_ids=entry_ids))

        for row in rows["play_history"]:
            entity_id = new_id("play_history", row)
            if not entity_id:
                continue
            media_id = mapping.get(f"media_assets:{row.get('media_id')}")
            if row.get("media_id") is not None and media_id is None:
                anomalies.append({"table": "play_history", "record": row, "reason": "播放记录的原媒体不存在，已保留独立记录"})
            write("play", PlayRecord(id=entity_id, media_id=media_id, title=row.get("title") or "历史记录",
                                     seconds_played=seconds(row.get("seconds_played"), "play_history", row),
                                     started_at=row.get("started_at") or row.get("play_date") or ""))
        for row in rows["download_history"]:
            entity_id = new_id("download_history", row)
            if entity_id:
                session.add(LegacyDownload(id=entity_id, title=row.get("title") or "未命名", status=row.get("status") or "",
                                           download_time=row.get("download_time") or "", url=_page(row.get("url") or "")))

    # Full paths and raw error text stay in the private V1 snapshot.
    (backup / "download_history.json").write_text(json.dumps(rows["download_history"], ensure_ascii=False, indent=2), encoding="utf-8")
    report = dict(backup=str(backup), mapping=mapping, anomalies=anomalies, by_table=counts,
                  imported=sum(c["imported"] for c in counts.values()), skipped=sum(c["skipped"] for c in counts.values()))
    (backup / "migration-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report
