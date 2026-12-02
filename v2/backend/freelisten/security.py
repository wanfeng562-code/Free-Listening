from __future__ import annotations

import hashlib
import os
import secrets
import threading
import time
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from cryptography.fernet import Fernet

from .database import AccessToken, Store
from .errors import DomainError


class Vault:
    """Device-local encrypted secrets. Neither this key nor ciphertext is synced/exported."""
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        key_path = directory / "secret.key"
        key = os.getenv("FREELISTEN_SECRET_KEY", "").encode()
        if not key:
            if not key_path.exists():
                fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(Fernet.generate_key())
            key = key_path.read_bytes()
        self.cipher = Fernet(key)
        self.path = directory / "secrets.enc"
        self.lock = threading.RLock()

    def read(self) -> dict:
        import json
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.cipher.decrypt(self.path.read_bytes()))
        except Exception as exc:
            raise DomainError("VAULT_UNAVAILABLE", "无法解密本机凭据，请恢复对应密钥", 503) from exc

    def set(self, key: str, value):
        import json
        with self.lock:
            data = self.read()
            data[key] = value
            temp = self.path.with_suffix(".tmp")
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(self.cipher.encrypt(json.dumps(data).encode()))
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, self.path)


class Auth:
    def __init__(self, store: Store, password_hash: str):
        self.store, self.password_hash = store, password_hash
        self.failures: dict[str, tuple[int, float]] = {}

    def login(self, password: str, address: str) -> str:
        count, until = self.failures.get(address, (0, 0))
        if count >= 5 and time.monotonic() < until:
            raise DomainError("RATE_LIMITED", "登录尝试过多，请稍后重试", 429, True)
        try:
            if not self.password_hash:
                raise DomainError("AUTH_NOT_CONFIGURED", "请先在部署环境配置管理员密码哈希", 503)
            PasswordHasher().verify(self.password_hash, password)
        except VerificationError as exc:
            self.failures[address] = (count + 1 if time.monotonic() < until else 1, time.monotonic() + 60)
            raise DomainError("INVALID_LOGIN", "密码错误", 401) from exc
        self.failures.pop(address, None)
        return self.issue("browser", "浏览器", 7 * 86400)

    def issue(self, kind: str, label: str, lifetime: int = 365 * 86400) -> str:
        token = secrets.token_urlsafe(32)
        with self.store.transaction() as s:
            s.add(AccessToken(digest=self.digest(token), kind=kind, label=label, expires=int(time.time()) + lifetime))
        return token

    @staticmethod
    def digest(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def check(self, token: str) -> str | None:
        if not token:
            return None
        with self.store.transaction() as s:
            row = s.get(AccessToken, self.digest(token))
            return row.kind if row and row.expires > time.time() else None

    def revoke(self, token: str):
        with self.store.transaction() as s:
            row = s.get(AccessToken, self.digest(token))
            if row:
                s.delete(row)
