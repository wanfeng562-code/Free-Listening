"""Decode generated fixtures through real mpv JSON IPC without a visible window or sound.

This verifies codecs/IPC, not GPU rendering, HWND embedding or high-DPI layout.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
HIDDEN = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}


class IPC:
    def __init__(self, path: str):
        deadline = time.monotonic() + 10
        while True:
            try:
                if os.name == "nt":
                    self.connection = open(path, "r+b", buffering=0)
                else:
                    import socket
                    self.socket = socket.socket(socket.AF_UNIX)
                    self.socket.connect(path)
                    self.connection = self.socket.makefile("rwb", buffering=0)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.05)
        self.serial = 0

    def command(self, *command):
        self.serial += 1
        request_id = self.serial
        self.connection.write((json.dumps({"command": command, "request_id": request_id}) + "\n").encode())
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            line = self.connection.readline()
            if not line:
                raise ConnectionError("mpv IPC closed")
            message = json.loads(line)
            if message.get("request_id") == request_id:
                assert message["error"] == "success", message
                return message.get("data")
        raise TimeoutError(command[0])

    def wait(self, property_name, predicate, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                value = self.command("get_property", property_name)
                if predicate(value):
                    return value
            except AssertionError:
                pass  # A property is unavailable until decoding has started.
            time.sleep(0.05)
        raise TimeoutError(f"mpv property {property_name}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mpv", type=Path, required=True)
    parser.add_argument("--ffmpeg", default=shutil.which("ffmpeg") or "ffmpeg")
    args = parser.parse_args()
    (ROOT / ".runtime").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mpv-smoke-", dir=ROOT / ".runtime") as directory:
        data = Path(directory)
        fixtures = []
        for extension, codec in {"mp3": "libmp3lame", "m4a": "aac", "flac": "flac", "wav": "pcm_s16le", "opus": "libopus"}.items():
            path = data / f"中文音频.{extension}"
            subprocess.run([args.ffmpeg, "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "6", "-c:a", codec, str(path)], check=True, **HIDDEN)
            fixtures.append(path)
        for extension in ("mp4", "mkv", "webm"):
            path = data / f"中文视频.{extension}"
            codec = "libvpx-vp9" if extension == "webm" else "libx264"
            subprocess.run([args.ffmpeg, "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=12", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "6", "-c:v", codec, "-c:a", "libopus" if extension == "webm" else "aac", str(path)], check=True, **HIDDEN)
            fixtures.append(path)
        pipe = rf"\\.\pipe\freelisten-smoke-{uuid4()}" if os.name == "nt" else str(data / "mpv.sock")
        with (data / "mpv.log").open("w", encoding="utf-8") as log:
            process = subprocess.Popen([str(args.mpv.resolve()), "--no-config", "--idle=yes", "--vo=null", "--ao=null", "--no-terminal", "--ytdl=no", f"--input-ipc-server={pipe}"], stdout=log, stderr=log, **HIDDEN)
            ipc = None
            watchdog = threading.Timer(90, process.kill)
            watchdog.daemon = True
            watchdog.start()
            try:
                ipc = IPC(pipe)
                for path in fixtures:
                    ipc.command("loadfile", str(path), "replace", -1, {"start": "0"})
                    ipc.command("set_property", "pause", False)
                    ipc.wait("time-pos", lambda value: value is not None and value > 0.1)
                    ipc.command("set_property", "pause", True)
                    assert ipc.command("get_property", "duration") > 5
                    ipc.command("seek", 2, "absolute+exact")
                    ipc.wait("time-pos", lambda value: 1.8 <= (value or 0) <= 2.3)
                    assert any(t["type"] == "audio" for t in ipc.command("get_property", "track-list"))
                    print(f"Decoded and sought: {path.suffix}", flush=True)
                subtitle = data / "sample.srt"
                subtitle.write_text("1\n00:00:00,000 --> 00:00:05,000\nSubtitle smoke test\n", encoding="utf-8")
                ipc.command("sub-add", str(subtitle), "select")
                ipc.wait("track-list", lambda tracks: any(t["type"] == "sub" and t.get("selected") for t in tracks))
                # Exercise the same split video/audio loadfile options as the native bridge.
                ipc.command("loadfile", str(fixtures[-1]), "replace", -1, {"start": "2", "audio-file": str(fixtures[3])})
                ipc.wait("track-list", lambda tracks: sum(t["type"] == "audio" for t in tracks) >= 2)
                ipc.command("set_property", "speed", 2)
                ipc.command("set_property", "pause", False)
                ipc.wait("idle-active", bool)
                print("mpv: MP3/M4A/FLAC/WAV/Opus, MP4/MKV/WebM, real decoding, pause, seek, subtitles, split streams and EOF passed")
                ipc.command("quit")
            finally:
                watchdog.cancel()
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=10)
                if ipc:
                    ipc.connection.close()


if __name__ == "__main__":
    main()
