"""Run the desktop React archive journey in Chrome against an isolated Quark fixture.

Build the frontend first. Requires Node, Playwright/Chrome, ffmpeg, ffprobe and mpv.
The SQL database, named provider accounts, remote files and video exist only for this run.
"""
import json
import os
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

from smoke_drives import DRIVES, ROOT, VIDEO, Settings, create_app, prepare, serve


class FixtureDrive:
    def __init__(self, directory):
        self.directory = directory
        directory.mkdir()
        self.downloads = 0
        self.uploads = 0

    def status(self):
        connected = not (self.directory / "offline").exists()
        return {"connected": connected, "account_id": self.directory.name if connected else ""}

    def upload(self, path, object_key):
        self.uploads += 1
        shutil.copyfile(path, self.directory / object_key)
        return object_key

    def download(self, remote_id, destination):
        self.downloads += 1
        shutil.copyfile(self.directory / remote_id, destination)


def main():
    frontend = ROOT / "frontend"
    if not (frontend / "dist/index.html").is_file():
        raise SystemExit("先在 v2/frontend 执行 npm run build")
    mpv = os.environ.get("FREELISTEN_MPV") or shutil.which("mpv") or str(ROOT / ".toolchains/mpv/mpv.exe")
    with tempfile.TemporaryDirectory(prefix="freelisten-ui-archive-") as temp:
        directory = Path(temp)
        settings = Settings(mode="desktop", data_dir=directory / "profile", frontend_dir=frontend / "dist",
                            desktop_token=secrets.token_urlsafe(32))
        drives = {name: FixtureDrive(directory / name) for name in DRIVES}
        app = create_app(settings, drive_providers=drives)
        fixture = prepare(directory, app.state.store, settings)
        (directory / "quark/offline").touch()
        with serve(app) as client:
            params = {**fixture, "mode": "fixture", "origin": str(client.base_url).removesuffix("/api/v1/"), "token": settings.desktop_token,
                      "sourcePath": str(directory / VIDEO), "mpv": mpv}
            result = subprocess.run(["node", str(frontend / "e2e/drive-journey.mjs")],
                                    input=json.dumps(params), text=True, encoding="utf-8", check=True,
                                    capture_output=True, timeout=120)
            receipt = json.loads(result.stdout)
            if drives["quark"].uploads != 2:
                raise AssertionError("retry unexpectedly uploaded a verified replica")
            if drives["quark"].downloads != 5:
                raise AssertionError("missing independent readback, verification or playback download")
        print(json.dumps(receipt, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        # The browser helper emits only assertion messages and a sanitized failure report.
        raise SystemExit(exc.stderr or str(exc)) from None
