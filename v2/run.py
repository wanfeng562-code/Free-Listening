"""Start the local browser development preview, preserving the V1 checkout and data."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description="FreeListen V2 development preview")
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    python = ROOT / (".venv/Scripts/python.exe" if os.name == "nt" else ".venv/bin/python")
    vite = ROOT / "frontend/node_modules/vite/bin/vite.js"
    if not python.is_file() or not vite.is_file():
        parser.error("请先按 v2/README.md 安装 Python 和前端依赖")
    runtime = ROOT / ".runtime"
    runtime.mkdir(exist_ok=True)
    bootstrap = runtime / "bootstrap.json"
    bootstrap.unlink(missing_ok=True)
    env = {**os.environ, "PYTHONPATH": str(ROOT / "backend")}
    service = subprocess.Popen([str(python), "-m", "freelisten", "--mode", "desktop", "--data-dir", str(runtime / "preview-data"), "--port", "0", "--bootstrap-file", str(bootstrap)], cwd=ROOT, env=env)
    frontend = None
    try:
        started = time.monotonic()
        while not bootstrap.is_file():
            if service.poll() is not None or time.monotonic() - started > 30:
                raise RuntimeError("媒体服务未能启动")
            time.sleep(0.1)
        json.loads(bootstrap.read_text(encoding="utf-8"))
        frontend = subprocess.Popen([shutil.which("node") or "node", str(vite), "--host", "127.0.0.1", "--port", "1420", "--strictPort"], cwd=ROOT / "frontend", env=env)
        print("FreeListen preview: http://127.0.0.1:1420 (Ctrl+C to stop)")
        if not args.no_open:
            webbrowser.open("http://127.0.0.1:1420")
        while service.poll() is None and frontend.poll() is None:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for child in (frontend, service):
            if child and child.poll() is None:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(child.pid), "/T", "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
                else:
                    child.terminate()
                child.wait(timeout=10)
        bootstrap.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
