"""Run Vite and Tauri with process ownership and predictable paths."""
import os
import shutil
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
environment = dict(os.environ)
portable = ROOT / ".toolchains/cargo/bin"
if not shutil.which("cargo") and portable.is_dir():
    environment["CARGO_HOME"] = str(ROOT / ".toolchains/cargo")
    environment["RUSTUP_HOME"] = str(ROOT / ".toolchains/rustup")
    environment["PATH"] = str(portable) + os.pathsep + environment.get("PATH", "")
node = shutil.which("node") or "node"
frontend = subprocess.Popen([node, str(ROOT / "frontend/node_modules/vite/bin/vite.js"), "--host", "127.0.0.1", "--port", "1420", "--strictPort"], cwd=ROOT / "frontend", env=environment)
desktop = None
try:
    time.sleep(1)
    if frontend.poll() is not None:
        raise RuntimeError("前端启动失败，请检查 1420 端口和 Node 依赖")
    desktop = subprocess.Popen([node, str(ROOT / "frontend/node_modules/@tauri-apps/cli/tauri.js"), "dev"], cwd=ROOT / "desktop", env=environment)
    desktop.wait()
except KeyboardInterrupt:
    pass
finally:
    for process in (desktop, frontend):
        if process and process.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            else:
                process.terminate()
            process.wait(timeout=10)
