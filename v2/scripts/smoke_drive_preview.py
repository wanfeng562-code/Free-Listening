"""Click the original acceptance playlist while reading a single verified drive replica.

By default reads a real drive once. Use --fixture for a fully local rehearsal.
Only the disposable database clone loses its local_locations row. Its API allows reads
and playback-session creation, and the adapter exposes no upload or authorization method.
"""
import argparse
from contextlib import closing
import json
import os
import secrets
import shutil
import sqlite3
import subprocess
import tempfile
from pathlib import Path

from fastapi.responses import JSONResponse
from smoke_drives import DRIVES, ROOT, VIDEO, Settings, Store, checksum, create_app, prepare, serve
from freelisten.drive_archive import ArchiveService
from freelisten.errors import DomainError


class ReadOnlyReplica:
    def __init__(self, provider):
        self.provider = provider
        self.reads = 0

    def status(self):
        return self.provider.status()

    def download(self, remote_id, destination):
        self.reads += 1
        if self.reads > 1:
            raise DomainError("PREVIEW_READ_LIMIT", "验收只允许取回一次云端测试片", 409)
        self.provider.download(remote_id, destination)

    def close(self):
        if hasattr(self.provider, "close"):
            self.provider.close()


def source_state(db, fixture):
    mid, pid = fixture["media_id"], fixture["playlist_id"]
    with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
        conn.execute("BEGIN")
        rows = conn.execute("SELECT detail FROM drive_archives WHERE media_id=?", (mid,)).fetchone()
        locations = conn.execute("SELECT path FROM local_locations WHERE media_id=? ORDER BY path", (mid,)).fetchall()
        playlist = conn.execute("SELECT payload FROM entities WHERE id=? AND deleted=0", (pid,)).fetchone()
        entries = conn.execute("SELECT id,media_id FROM playlist_items WHERE playlist_id=? ORDER BY position", (pid,)).fetchall()
        if not rows or not playlist:
            raise RuntimeError("验收数据库中缺少该片的归档或歌单")
        return json.loads(rows[0]), locations, json.loads(playlist[0]), entries


def preview(directory, provider_name, provider, mpv, ffprobe):
    fixture = json.loads((directory / "fixture.json").read_text(encoding="utf-8"))
    source = directory / VIDEO
    db = directory / "profile/library.sqlite3"
    if source.is_symlink() or source.stat().st_size != fixture["size"] or checksum(source) != fixture["sha256"]:
        raise RuntimeError("本地验收原片缺失或已改变")
    before = source_state(db, fixture)
    archive, locations, _, entries = before
    replica = archive["replicas"].get(provider_name, {})
    if (archive["state"] == "released" or locations != [(str(source),)]
            or entries != [(entry, fixture["media_id"]) for entry in fixture["entry_ids"]]):
        raise RuntimeError("原片位置、夸克归档或歌单条目与预期不符")
    if (replica.get("state") != "verified" or replica.get("bytes") != fixture["size"]
            or replica.get("sha256") != fixture["sha256"]):
        raise RuntimeError("所选网盘尚未完成此片的独立回读校验")
    reader = ReadOnlyReplica(provider)
    with tempfile.TemporaryDirectory(prefix="freelisten-readonly-preview-") as work:
        clone = Path(work) / "library.sqlite3"
        with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as original, closing(sqlite3.connect(clone)) as copy:
            original.backup(copy)
            config = copy.execute("SELECT value FROM local_settings WHERE key='sync_config'").fetchone()
            if (config and json.loads(config[0]).get("enabled")) or copy.execute("SELECT 1 FROM jobs LIMIT 1").fetchone():
                raise RuntimeError("验收需要无后台任务和自动同步的独立测试库")
            with copy:
                removed = copy.execute("DELETE FROM local_locations WHERE media_id=? AND path=?", (fixture["media_id"], str(source)))
                if removed.rowcount != 1:
                    raise RuntimeError("未能解除临时库中的本地路径")
        settings = Settings(mode="desktop", data_dir=Path(work), frontend_dir=ROOT / "frontend/dist",
                            desktop_token=secrets.token_urlsafe(32), ffprobe=ffprobe)
        app = create_app(settings, drive_providers={provider_name: reader})

        @app.middleware("http")
        async def playback_only(request, call_next):
            if request.method not in {"GET", "HEAD"} and (request.method, request.url.path) != ("POST", "/api/v1/playback-sessions"):
                return JSONResponse({"message": "只读验收"}, 403)
            return await call_next(request)

        with serve(app) as client:
            params = {**fixture, "mode": "preview", "origin": str(client.base_url).removesuffix("/api/v1/"),
                      "token": settings.desktop_token, "mpv": str(mpv), "ffprobe": ffprobe}
            run = subprocess.run(["node", str(ROOT / "frontend/e2e/drive-journey.mjs")], input=json.dumps(params),
                                 text=True, encoding="utf-8", capture_output=True, timeout=260)
            if run.returncode:
                raise RuntimeError(run.stderr or "原歌单界面回放失败")
            result = json.loads(run.stdout)
    if reader.reads != 1 or source_state(db, fixture) != before or checksum(source) != fixture["sha256"]:
        raise RuntimeError("未能确认指定云端副本、原片或验收库状态")
    return {**result, "provider": provider_name, "downloads": reader.reads, "source_preserved": True,
            "original_playlist_and_archive_unchanged": True, "required_providers": sorted(archive["replicas"]),
            "original_archive_state": archive["state"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=DRIVES, default="quark")
    parser.add_argument("--fixture", action="store_true")
    parser.add_argument("--mpv", type=Path, default=os.getenv("FREELISTEN_MPV") or shutil.which("mpv") or ROOT / ".toolchains/mpv/mpv.exe")
    args = parser.parse_args()
    directory = ROOT / ".runtime/drive-acceptance"
    settings = Settings.from_env().model_copy(update={"mode": "desktop", "data_dir": directory / "profile"})
    if args.fixture:
        from smoke_drives_ui import FixtureDrive
        with tempfile.TemporaryDirectory(prefix="freelisten-preview-input-") as temp:
            directory = Path(temp)
            settings.data_dir = directory / "profile"
            drives = {name: FixtureDrive(directory / name) for name in DRIVES}
            store = Store(settings.data_dir / "library.sqlite3")
            try:
                fixture = prepare(directory, store, settings)
                ArchiveService(store, settings, drives).archive(fixture["media_id"], DRIVES)
            finally:
                store.close()
            result = preview(directory, args.provider, drives[args.provider], args.mpv, settings.ffprobe)
    else:
        from freelisten.drive_quark import QuarkDrive
        from freelisten.security import Vault
        if not (settings.data_dir / "library.sqlite3").is_file():
            raise RuntimeError("尚未建立验收数据库")
        provider = QuarkDrive(settings, Vault(settings.data_dir))
        result = preview(directory, args.provider, provider, args.mpv, settings.ffprobe)
    print(json.dumps({**result, "fixture": args.fixture}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as error:
        raise SystemExit(str(error)) from None
