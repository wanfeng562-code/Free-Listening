"""Run production-service tests, shared-domain tests and the frontend build."""
import os
import shutil
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
runtime = ROOT / ".runtime"
runtime.mkdir(exist_ok=True)
environment = {**os.environ, "PYTHONPATH": str(ROOT / "backend"), "PYTHONIOENCODING": "utf-8"}
subprocess.run([sys.executable, "-m", "pytest", str(ROOT / "backend/tests"), "-q", "-p", "no:cacheprovider", "--basetemp", str(runtime / f"pytest-{uuid4()}")], check=True, env=environment)
subprocess.run([sys.executable, str(ROOT / "scripts/export_openapi.py")], check=True, env=environment)
node = shutil.which("node") or "node"
for executable, arguments in [
    ("openapi-typescript/bin/cli.js", ["../backend/openapi.json", "-o", "src/generated/api.ts"]),
    ("vitest/vitest.mjs", ["run"]),
    ("typescript/bin/tsc", ["--noEmit"]),
    ("vite/bin/vite.js", ["build"]),
]:
    subprocess.run([node, str(ROOT / "frontend/node_modules" / executable), *arguments], cwd=ROOT / "frontend", check=True)
