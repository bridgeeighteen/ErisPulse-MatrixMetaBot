"""一次性领取码与 Token 加密存储。"""

from __future__ import annotations

import base64
import hashlib
import os
import secrets
from pathlib import Path
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

CODE_PREFIX = "mbc_"


def generate_code() -> str:
    """生成 256-bit 一次性领取码。"""
    return CODE_PREFIX + secrets.token_urlsafe(32)


def hash_code(code: str) -> str:
    return hashlib.sha256(code.encode("utf-8")).hexdigest()


def _normalize_key(value: str) -> bytes:
    """接受 Fernet key 或任意高熵字符串，统一成 Fernet key。"""
    raw = value.strip().encode("utf-8")
    try:
        if len(raw) == 44:
            base64.urlsafe_b64decode(raw)
            Fernet(raw)
            return raw
    except Exception:
        pass
    return base64.urlsafe_b64encode(hashlib.sha256(raw).digest())


class TokenVault:
    """待领取 Token 的对称加密存储。"""

    def __init__(
        self,
        secret_key: str = "",
        *,
        env_var: str = "MATRIXMETABOT_SECRET_KEY",
        key_path: Optional[Path] = None,
    ):
        self._key_path = Path(key_path or (Path("data") / "MatrixMetaBot" / "claim.key"))
        key_material = (secret_key or os.environ.get(env_var, "")).strip()
        if key_material:
            self._fernet = Fernet(_normalize_key(key_material))
            self._key_source = "config/env"
        else:
            self._fernet = Fernet(self._load_or_create_key_file())
            self._key_source = str(self._key_path)

    @property
    def key_source(self) -> str:
        return self._key_source

    def _load_or_create_key_file(self) -> bytes:
        self._key_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self._key_path.parent, 0o700)
        except OSError:
            pass
        if self._key_path.is_file():
            value = self._key_path.read_bytes().strip()
            try:
                Fernet(value)
                return value
            except Exception as exc:
                raise ValueError(f"invalid claim key file: {self._key_path}") from exc
        key = Fernet.generate_key()
        # O_EXCL 避免两个进程同时首次启动时互相覆盖
        try:
            fd = os.open(self._key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(key)
        except FileExistsError:
            return self._key_path.read_bytes().strip()
        except OSError as exc:
            raise ValueError(f"cannot create claim key file: {self._key_path}") from exc
        try:
            os.chmod(self._key_path, 0o600)
        except OSError:
            pass
        return key

    def encrypt(self, value: str) -> str:
        return self._fernet.encrypt(value.encode("utf-8")).decode("ascii")

    def decrypt(self, value: str) -> str:
        try:
            return self._fernet.decrypt(value.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError, TypeError) as exc:
            raise ValueError("claim token cannot be decrypted") from exc
