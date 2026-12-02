"""Prepare/resume a Quark acceptance run using only a generated test video."""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import httpx
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from freelisten.app import create_app
from freelisten.config import Settings
from freelisten.contracts import PlaylistInput
from freelisten.database import Store
from freelisten.library import Library, subprocess_options

DRIVES = ["quark"]
VIDEO = "网盘归档验收.mp4"


def checksum(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def prepare(directory, store, settings):
    manifest = directory / "fixture.json"
    path = directory / VIDEO
    if manifest.exists():
        return json.loads(manifest.read_text(encoding="utf-8"))
    subprocess.run([settings.ffmpeg, "-hide_banner", "-v", "error", "-nostdin", "-n",
                    "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24", "-f", "lavfi", "-i",
                    "sine=frequency=440:sample_rate=48000", "-t", "4", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-movflags", "+faststart", str(path)], check=True, **subprocess_options())
    item = Library(store, settings).import_file(path)
    playlist = PlaylistInput(name="夸克归档验收", items=[item["id"]], entry_ids=[uuid4()])
    row = store.put("playlist", playlist.model_dump(mode="json"))
    data = dict(media_id=item["id"], playlist_id=row["id"], entry_ids=row["entry_ids"],
                size=path.stat().st_size, sha256=checksum(path))
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


@contextmanager
def serve(app):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 20
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("本机验收服务启动失败")
                time.sleep(.05)
            with httpx.Client(base_url=f"http://127.0.0.1:{port}/api/v1/", trust_env=False,
                              headers={"Authorization": "Bearer " + app.state.settings.desktop_token}, timeout=900) as client:
                yield client
        finally:
            server.should_exit = True
            thread.join(15)


def request(client, method, route, **kwargs):
    response = client.request(method, route, **kwargs)
    if not response.is_success:
        error = response.json()
        raise RuntimeError(f"{error.get('code')}: {error.get('message')}")
    return response.json()


def exercise(client, directory, fixture, mpv, ffprobe="ffprobe"):
    mid = fixture["media_id"]
    endpoint = f"media/{mid}/archive"
    path = directory / VIDEO
    def playlist():
        data = request(client, "GET", f"playlists/{fixture['playlist_id']}/tracks")
        if data["playlist"]["entry_ids"] != fixture["entry_ids"] or [item["id"] for item in data["items"]] != [mid]:
            raise RuntimeError("测试歌单或条目标识已变化")
        return data["items"][0]["id"]
    playlist()
    status = request(client, "GET", endpoint)
    if status["state"] != "released":
        if not path.is_file() or path.is_symlink() or checksum(path) != fixture["sha256"]:
            raise RuntimeError("测试视频缺失或已改变")
        result = client.post(endpoint, json={"providers": DRIVES})
        status = request(client, "GET", endpoint)
        public = {rep["provider"]: rep["state"] for rep in status["replicas"]}
        print(json.dumps({"replicas": public, "source_present": path.is_file()}, ensure_ascii=False))
        if not result.is_success:
            raise RuntimeError(result.json().get("message", "归档未完成"))
        if (status["state"] != "verified" or status["sha256"] != fixture["sha256"] or
                Path(status["local_path"]) != path or set(public) != set(DRIVES) or set(public.values()) != {"verified"}):
            raise RuntimeError("未能确认夸克副本和本地测试文件")
        request(client, "POST", endpoint + "/release", json={"providers": DRIVES})
    if path.exists():
        raise RuntimeError("本地原文件仍存在")
    playback = request(client, "POST", "playback-sessions", json={"media_id": playlist(), "mode": "video"})
    # The media ticket is temporary and is never written to the receipt.
    url = playback["streams"][0]["url"]
    with httpx.Client(trust_env=False) as stream:
        sample = stream.get(url, headers={"Range": "bytes=0-127"})
        if sample.status_code != 206 or len(sample.content) != 128:
            raise RuntimeError("回放的分段读取失败")
        with stream.stream("GET", url) as video:
            video.raise_for_status()
            digest = hashlib.sha256()
            for chunk in video.iter_bytes():
                digest.update(chunk)
    if digest.hexdigest() != fixture["sha256"]:
        raise RuntimeError("播放流与原视频不一致")
    metadata = subprocess.run([ffprobe, "-v", "error", "-show_entries", "stream=codec_type,codec_name",
                               "-of", "json", url], capture_output=True, timeout=30, **subprocess_options())
    if metadata.returncode:
        raise RuntimeError("无法读取归档视频的音视频轨道")
    tracks = json.loads(metadata.stdout)["streams"]
    if {track["codec_type"] for track in tracks} != {"video", "audio"}:
        raise RuntimeError("回放缺少测试片中的音频或视频轨道")
    result = subprocess.run([str(mpv), "--no-config", "--ao=null", "--vo=null", "--ytdl=no",
                             "--no-terminal", "--really-quiet", "--frames=36", url], timeout=30, **subprocess_options())
    if result.returncode:
        raise RuntimeError("mpv 解码失败")
    return dict(playlist_id=fixture["playlist_id"], media_id=mid, entry_ids=fixture["entry_ids"], sha256=digest.hexdigest(),
                bytes=fixture["size"], local_released=True, range_status=206, tracks=tracks, mpv_exit=result.returncode)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "status", "authorize", "run"])
    parser.add_argument("--provider", choices=DRIVES)
    parser.add_argument("--manual-code", action="store_true", help="在本机终端输入夸克官方页面提供的一次性授权码")
    parser.add_argument("--mpv", type=Path, default=shutil.which("mpv") or ROOT / ".toolchains/mpv/mpv.exe")
    args = parser.parse_args()
    directory = ROOT / ".runtime/drive-acceptance"
    directory.mkdir(parents=True, exist_ok=True)
    settings = Settings.from_env().model_copy(update={"mode": "desktop", "data_dir": directory / "profile",
                                                       "desktop_token": secrets.token_urlsafe(32)})
    store = Store(settings.data_dir / "library.sqlite3")
    try:
        fixture = prepare(directory, store, settings)
    finally:
        store.close()
    print(json.dumps(fixture, ensure_ascii=False))
    if args.action == "prepare":
        return 0
    app = create_app(settings)
    with serve(app) as client:
        if args.action == "authorize":
            if args.provider is None:
                parser.error("authorize 需要 --provider")
            prefix = f"drives/{args.provider}/authorize"
            if args.manual_code and args.provider != "quark":
                parser.error("--manual-code 仅用于夸克网盘")
            if args.manual_code:
                code = getpass.getpass("Quark authorization code: ").strip()
                attempt = request(client, "POST", "drives/quark/authorization-code", json={"code": code})
                del code
            else:
                attempt = request(client, "POST", prefix)
            if attempt.get("url"):
                print("请在本机浏览器打开以下官方授权地址", attempt["url"], flush=True)
            while attempt["state"] == "pending":
                time.sleep(2)
                attempt = request(client, "GET", prefix + "/" + attempt["id"])
            print(attempt.get("message", attempt["state"]))
            return int(attempt["state"] != "connected")
        if args.action == "run":
            result = exercise(client, directory, fixture, args.mpv, settings.ffprobe)
            (directory / "live-receipt.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            print(json.dumps(result, ensure_ascii=False))
        elif args.action == "status":
            states = request(client, "GET", "drives")["providers"]
            for name, state in states.items():
                print(name, "已授权" if state["connected"] else state.get("message", "待授权"))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as error:
        sys.exit(str(error))
