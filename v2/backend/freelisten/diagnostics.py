from __future__ import annotations

import logging
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path


class Diagnostics:
    """Small device-local logs with no request bodies, query strings or upstream URLs."""
    def __init__(self, directory: Path):
        self.directory = directory
        self.logger = logging.Logger("freelisten.service", level=logging.INFO)
        self.handler = None

    def start(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        self.handler = RotatingFileHandler(self.directory / "service.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        self.handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        self.logger.addHandler(self.handler)

    def request(self, request_id: str, method: str, path: str, status: int, elapsed_ms: float):
        self.logger.info("request=%s method=%s route=%s status=%s elapsed_ms=%.1f", request_id, method, path, status, elapsed_ms)

    def failure(self, request_id: str, error: Exception):
        # Exception messages can contain signed URLs. Record only type and code locations.
        frames = " > ".join(f"{Path(f.filename).name}:{f.lineno}:{f.name}" for f in traceback.extract_tb(error.__traceback__))
        self.logger.error("request=%s exception=%s frames=%s", request_id, type(error).__name__, frames)

    def close(self):
        if self.handler:
            self.logger.removeHandler(self.handler)
            self.handler.close()
            self.handler = None
