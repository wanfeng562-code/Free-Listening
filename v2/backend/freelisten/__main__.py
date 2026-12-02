from __future__ import annotations

import argparse
import json
import multiprocessing
import secrets
import socket
from pathlib import Path

import uvicorn

from .config import Settings


def main():
    parser = argparse.ArgumentParser(description="FreeListen V2 service")
    parser.add_argument("--mode", choices=["desktop", "web"])
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--bootstrap-file", type=Path)
    parser.add_argument("--frontend-dir", type=Path)
    parser.add_argument("--hash-password", action="store_true")
    args = parser.parse_args()
    if args.hash_password:
        import getpass
        from argon2 import PasswordHasher
        print(PasswordHasher().hash(getpass.getpass("管理员密码: ")))
        return
    settings = Settings.from_env()
    if args.mode:
        settings.mode = args.mode
    if args.data_dir:
        settings.data_dir = args.data_dir
    if args.frontend_dir:
        settings.frontend_dir = args.frontend_dir
    if settings.mode == "desktop":
        if args.host not in {"127.0.0.1", "localhost", "::1"}:
            parser.error("桌面服务只能监听回环地址")
        settings.desktop_token = settings.desktop_token or secrets.token_urlsafe(32)
    elif not settings.password_hash:
        parser.error("Web 模式必须配置 FREELISTEN_PASSWORD_HASH")
    from .app import create_app
    app = create_app(settings)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((args.host, args.port))
    sock.listen(128)
    if args.bootstrap_file:
        args.bootstrap_file.parent.mkdir(parents=True, exist_ok=True)
        args.bootstrap_file.write_text(json.dumps({"url": f"http://127.0.0.1:{sock.getsockname()[1]}", "token": settings.desktop_token}), encoding="utf-8")
    try:
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        app.state.shutdown = lambda: setattr(server, "should_exit", True)
        server.run(sockets=[sock])
    finally:
        sock.close()
        if args.bootstrap_file:
            args.bootstrap_file.unlink(missing_ok=True)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
