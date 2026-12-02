"""Deterministic test upstream, using the real API, DB, auth and streaming routes."""
import sys
import os
import secrets
import tempfile
import wave
from pathlib import Path

import uvicorn
from argon2 import PasswordHasher

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from freelisten.app import create_app
from freelisten.config import Settings
from freelisten.provider import media_from_bili
from fastapi import Request, HTTPException


class TestProvider:
    def __init__(self, audio):
        self.audio = audio

    def search(self, keyword, page, order):
        return {"items": [media_from_bili({"bvid": "BV1234567890", "title": "夜色中的原声", "author": "测试音乐人", "duration": 30})], "total": 1}

    def inspect(self, value):
        return self.search("", 1, "")

    def extract(self, page_url, mode, quality):
        return {"streams": [{"path": str(self.audio), "kind": "audio"}], "duration_ms": 30000, "chapters": [], "formats": []}


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="freelisten-e2e-") as directory:
        data = Path(directory)
        audio = data / "audio.wav"
        with wave.open(str(audio), "wb") as file:
            file.setnchannels(1); file.setsampwidth(2); file.setframerate(8000); file.writeframes(b"\0\0" * 8000 * 30)
        settings = Settings(mode="web", data_dir=data, frontend_dir=ROOT / "frontend/dist", password_hash=PasswordHasher().hash("e2e-password"), secure_cookies=False)
        app = create_app(settings, provider=TestProvider(audio))
        server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=18765, access_log=False, log_level="warning"))

        @app.post("/__test_shutdown")
        def shutdown(request: Request):
            token = os.getenv("FREELISTEN_E2E_TOKEN", "")
            if not token or not secrets.compare_digest(request.headers.get("x-test-token", ""), token):
                raise HTTPException(403)
            server.should_exit = True
            return {"ok": True}

        server.run()
