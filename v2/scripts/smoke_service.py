"""Exercise the packaged executable, including a real spawned worker, in isolated data."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import tempfile
import time
import wave
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--executable", type=Path, default=ROOT / "desktop/binaries/freelisten-service-x86_64-pc-windows-msvc.exe")
    args = parser.parse_args()
    (ROOT / ".runtime").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="packaged-smoke-", dir=ROOT / ".runtime") as directory:
        data = Path(directory)
        source = data / "中文样例.wav"
        with wave.open(str(source), "wb") as file:
            file.setnchannels(1); file.setsampwidth(2); file.setframerate(8000); file.writeframes(b"\0\0" * 8000)
        bootstrap = data / "bootstrap.json"
        log = data / "service.log"
        with log.open("w", encoding="utf-8") as output:
            process = subprocess.Popen([str(args.executable.resolve()), "--mode", "desktop", "--port", "0", "--data-dir", str(data), "--bootstrap-file", str(bootstrap)], stdout=output, stderr=output, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            try:
                deadline = time.monotonic() + 40
                while not bootstrap.exists():
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError("Packaged service startup failed:\n" + log.read_text(encoding="utf-8", errors="replace"))
                    time.sleep(0.1)
                config = json.loads(bootstrap.read_text())
                with httpx.Client(base_url=config["url"], headers={"Authorization": "Bearer " + config["token"]}, timeout=10) as client:
                    assert client.get("/api/v1/health").json()["status"] == "ok"
                    response = client.post("/api/v1/jobs", json={"kind": "scan", "paths": [str(source)]})
                    response.raise_for_status()
                    deadline = time.monotonic() + 40
                    while time.monotonic() < deadline:
                        jobs = client.get("/api/v1/jobs").json()["items"]
                        if jobs[0]["state"] in {"completed", "failed"}:
                            break
                        time.sleep(0.2)
                    assert jobs[0]["state"] == "completed", jobs[0]
                    media = client.get("/api/v1/media").json()["items"][0]
                    drives = client.get("/api/v1/drives")
                    drives.raise_for_status()
                    assert set(drives.json()["providers"]) == {"quark"}
                    archive = f"/api/v1/media/{media['id']}/archive"
                    assert client.get(archive).json()["state"] == "none"
                    blocked = client.post(archive + "/release", json={"providers": ["quark"]})
                    assert blocked.status_code == 409 and source.is_file()
                    session = client.post("/api/v1/playback-sessions", json={"media_id": media["id"]}).json()
                    assert client.get(session["streams"][0]["url"], headers={"Range": "bytes=0-3"}).content == b"RIFF"
                    exported = client.get("/api/v1/data/export").text
                    assert str(data).replace("\\", "\\\\") not in exported
                    with client.stream("GET", "/api/v1/events") as event_stream:
                        event_stream.raise_for_status()
                        lines = event_stream.iter_lines()
                        assert next(lines) == "event: state"
                        assert next(lines).startswith("data:")
                        client.post("/api/v1/system/shutdown").raise_for_status()
                        # Shutdown must close an active event stream, allowing uvicorn to exit.
                        for _ in lines:
                            pass
                    print("Packaged executable: startup, migration, worker scan, Unicode paths, authenticated API, Range streaming and active SSE shutdown passed")
            finally:
                try:
                    process.wait(timeout=25)
                except subprocess.TimeoutExpired:
                    if os.name == "nt":
                        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
                    process.kill()
                    process.wait(timeout=10)


if __name__ == "__main__":
    main()
