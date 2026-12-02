"""Opt-in real Bili -> service proxy -> mpv smoke test using no personal data or cookies."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

from smoke_mpv import IPC, HIDDEN

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from freelisten.provider import Provider
from freelisten.security import Vault


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mpv", type=Path, required=True)
    parser.add_argument("--url", default="BV13x41117TL")
    parser.add_argument("--executable", type=Path, help="Use the packaged service instead of the source entry point")
    args = parser.parse_args()
    (ROOT / ".runtime").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="online-smoke-", dir=ROOT / ".runtime") as directory:
        data = Path(directory)
        media = Provider(Vault(data)).inspect(args.url)["items"][0]
        environment = {**os.environ, "PYTHONPATH": str(ROOT / "backend"), "PYTHONIOENCODING": "utf-8"}
        bootstrap = data / "bootstrap.json"
        with (data / "service.log").open("w", encoding="utf-8") as log:
            entry = [str(args.executable.resolve())] if args.executable else [sys.executable, "-m", "freelisten"]
            service = subprocess.Popen([*entry, "--mode", "desktop", "--data-dir", str(data), "--port", "0", "--bootstrap-file", str(bootstrap)], env=environment, stdout=log, stderr=log, **HIDDEN)
            player = None
            ipc = None
            try:
                deadline = time.monotonic() + 30
                while not bootstrap.exists():
                    if service.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError("Isolated online service failed to start")
                    time.sleep(0.1)
                config = json.loads(bootstrap.read_text())
                with httpx.Client(base_url=config["url"], headers={"Authorization": "Bearer " + config["token"]}, timeout=60) as client:
                    client.post("/api/v1/media", json=media).raise_for_status()
                    pipe = rf"\\.\pipe\freelisten-online-{service.pid}" if os.name == "nt" else str(data / "player.sock")
                    player = subprocess.Popen([str(args.mpv.resolve()), "--no-config", "--idle=yes", "--vo=null", "--ao=null", "--no-terminal", "--ytdl=no", "--cache-secs=2", f"--input-ipc-server={pipe}"], stdout=log, stderr=log, **HIDDEN)
                    ipc = IPC(pipe)
                    for mode in ("audio", "video"):
                        response = client.post("/api/v1/playback-sessions", json={"media_id": media["id"], "mode": mode})
                        response.raise_for_status()
                        playback = response.json()
                        # Query parameters contain temporary tickets and are intentionally not printed.
                        main_stream = playback["streams"][0]
                        with client.stream("GET", main_stream["url"], headers={"Range": "bytes=0-4095"}) as streamed:
                            assert streamed.status_code == 206
                            assert streamed.headers["Content-Range"].startswith("bytes 0-4095/")
                            assert next(streamed.iter_bytes())
                        options = {"start": "0"}
                        if len(playback["streams"]) > 1:
                            options["audio-file"] = playback["streams"][1]["url"]
                        ipc.command("loadfile", main_stream["url"], "replace", -1, options)
                        ipc.command("set_property", "pause", False)
                        ipc.wait("time-pos", lambda v: v is not None and v > 0.2, timeout=30)
                        ipc.command("set_property", "pause", True)
                        tracks = ipc.command("get_property", "track-list")
                        assert any(t["type"] == "audio" for t in tracks)
                        if mode == "video":
                            assert any(t["type"] == "video" for t in tracks)
                        print(f"Real Bili {mode}: parsed, proxied, Range validated and decoded", flush=True)
                    saved = client.get(f"/api/v1/media/{media['id']}").json()
                    assert saved["sources"][0]["cid"]
                    client.post("/api/v1/system/shutdown")
            finally:
                if player:
                    player.terminate()
                    player.wait(timeout=10)
                if ipc:
                    ipc.connection.close()
                try:
                    service.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    if os.name == "nt":
                        subprocess.run(["taskkill", "/PID", str(service.pid), "/T", "/F"], capture_output=True, **HIDDEN)
                    service.kill()
                    service.wait(timeout=10)


if __name__ == "__main__":
    main()
