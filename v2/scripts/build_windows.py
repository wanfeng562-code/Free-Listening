"""Reproducible Windows build using explicitly supplied media executables."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TRIPLE = "x86_64-pc-windows-msvc"


def collect_notices(resources: Path):
    shutil.copy2(ROOT / "THIRD_PARTY_NOTICES.md", resources / "THIRD_PARTY_NOTICES.md")
    shutil.copy2(ROOT / "backend/requirements.lock", resources / "python-requirements.lock")
    notices = resources / "third-party"
    for line in (ROOT / "backend/requirements.lock").read_text().splitlines():
        if "==" not in line:
            continue
        distribution = metadata.distribution(line.split("==")[0])
        for file in distribution.files or []:
            if ".dist-info" in str(file) and any(word in file.name.upper() for word in ("LICENSE", "COPYING", "NOTICE")):
                source = distribution.locate_file(file)
                if source.is_file():
                    destination = notices / "python" / distribution.metadata["Name"] / file.name
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, destination)
    for package in ("react", "react-dom", "scheduler", "lucide-react", "@tauri-apps/api", "@tauri-apps/plugin-dialog"):
        for source in (ROOT / "frontend/node_modules" / package).glob("*LICENSE*"):
            if source.is_file():
                destination = notices / "frontend" / package / source.name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.is_file():
        notices.mkdir(exist_ok=True)
        shutil.copy2(python_license, notices / "PYTHON-LICENSE.txt")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mpv", type=Path, required=True)
    parser.add_argument("--ffmpeg", type=Path, default=shutil.which("ffmpeg"))
    parser.add_argument("--ffprobe", type=Path, default=shutil.which("ffprobe"))
    parser.add_argument("--service-only", action="store_true")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Windows 安装包需要在 Windows x64 构建")
    portable = ROOT / ".toolchains/cargo/bin"
    if not shutil.which("cargo") and portable.is_dir():
        os.environ["CARGO_HOME"] = str(ROOT / ".toolchains/cargo")
        os.environ["RUSTUP_HOME"] = str(ROOT / ".toolchains/rustup")
        os.environ["PATH"] = str(portable) + os.pathsep + os.environ.get("PATH", "")
    dependencies = {name: getattr(args, name) for name in ("mpv", "ffmpeg", "ffprobe")}
    if any(not path or not Path(path).is_file() for path in dependencies.values()):
        parser.error("请提供有效的 mpv、ffmpeg 与 ffprobe 可执行文件")
    binary_dir = ROOT / "desktop/binaries"
    binary_dir.mkdir(exist_ok=True)
    work = ROOT / ".runtime/pyinstaller"
    subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath", str(binary_dir), "--workpath", str(work), str(ROOT / "scripts/service.spec")], check=True, cwd=ROOT)
    provenance = {}
    for name, value in dependencies.items():
        path = Path(value).resolve()
        target = binary_dir / f"{name}-{TRIPLE}.exe"
        shutil.copy2(path, target)
        version = subprocess.run([str(path), "--version" if name == "mpv" else "-version"], capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
        provenance[name] = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "version": version.stdout.splitlines()[0] if version.stdout else "unknown", "build_information": version.stdout.splitlines()}
    # mpv's first-party Windows build also requires its bundled Vulkan loader.
    loader = Path(args.mpv).parent / "vulkan-1.dll"
    resources = ROOT / "desktop/runtime"
    resources.mkdir(exist_ok=True)
    if loader.is_file():
        shutil.copy2(loader, resources / loader.name)
    else:
        (resources / loader.name).unlink(missing_ok=True)
    collect_notices(resources)
    (resources / "build-manifest.json").write_text(json.dumps(provenance, indent=2), encoding="utf-8")
    if args.service_only:
        return
    node = shutil.which("node") or "node"
    subprocess.run([node, str(ROOT / "frontend/node_modules/typescript/bin/tsc"), "--noEmit"], cwd=ROOT / "frontend", check=True)
    subprocess.run([node, str(ROOT / "frontend/node_modules/vite/bin/vite.js"), "build"], cwd=ROOT / "frontend", check=True)
    subprocess.run([node, str(ROOT / "frontend/node_modules/@tauri-apps/cli/tauri.js"), "build", "--config", str(ROOT / "desktop/tauri.release.conf.json")], cwd=ROOT / "desktop", check=True)


if __name__ == "__main__":
    main()
