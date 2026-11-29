"""MatrixMetaBot 数据模型与异常。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, fields
from typing import Any, Optional

STATUS_PROVISIONING = "provisioning"
STATUS_ACTIVE = "active"
STATUS_REVOKED = "revoked"
STATUS_INCOMPLETE = "incomplete"


@dataclass(frozen=True)
class Requester:
    """发起项目操作的用户、框架权限与私聊邀请授权。"""

    user_id: str
    is_admin: bool = False
    invite_granted: bool = False


class ProvisionError(Exception):
    """可预期的业务错误。

    ``code``/``params`` 由命令或 Web 边界映射为用户文案；``str(exc)`` 保留给日志。
    """

    def __init__(
        self,
        message: str,
        *,
        code: str = "error",
        params: Optional[dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.code = code
        self.params = dict(params or {})


class BackendError(ProvisionError):
    """Synapse/MAS 后端错误。"""


class ConfigError(ProvisionError):
    """配置不完整或互相冲突。"""


class ClaimError(ProvisionError):
    """领取码无效、过期、已使用或解密失败。"""


class MatrixHTTPError(ProvisionError):
    """Matrix C-S API 错误。"""

    def __init__(
        self,
        message: str,
        *,
        status: int = 0,
        errcode: str = "",
    ):
        super().__init__(message, code="matrix_http")
        self.status = status
        self.errcode = errcode


@dataclass
class BackendUser:
    user_id: str
    localpart: str
    backend_ref: str
    is_admin: bool = False


@dataclass
class IssuedToken:
    access_token: str
    token_ref: str
    device_id: str
    expires_at: Optional[float] = None


@dataclass
class TempToken:
    access_token: str
    token_ref: str
    kind: str


@dataclass
class ProjectRecord:
    project: str
    backend: str
    server_name: str
    user_id: str
    localpart: str
    backend_user_ref: str
    creator: str
    display_name: str
    created_by: str
    created_at: float
    status: str = STATUS_PROVISIONING
    avatar_url: str = ""
    keep_auto_join_rooms: bool = True
    device_id: str = ""
    token_ref: str = ""
    token_expires_at: Optional[float] = None
    token_issued_at: float = 0.0
    last_claimed_at: float = 0.0
    claim_hash: str = ""
    claim_expires_at: float = 0.0
    last_error: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Any) -> Optional["ProjectRecord"]:
        if not isinstance(raw, dict):
            return None
        known = {f.name for f in fields(cls)}
        data = {k: v for k, v in raw.items() if k in known}
        required = {
            "project",
            "backend",
            "server_name",
            "user_id",
            "localpart",
            "backend_user_ref",
            "creator",
            "display_name",
            "created_by",
            "created_at",
        }
        if not required.issubset(data):
            return None
        try:
            return cls(**data)
        except (TypeError, ValueError):
            return None


@dataclass
class ClaimRecord:
    code_hash: str
    project: str
    backend: str
    creator: str
    token_enc: str
    user_id: str
    device_id: str
    homeserver: str
    token_ref: str
    token_expires_at: Optional[float]
    created_at: float
    expires_at: float
    issued_by: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: Any) -> Optional["ClaimRecord"]:
        if not isinstance(raw, dict):
            return None
        known = {f.name for f in fields(cls)}
        data = {k: v for k, v in raw.items() if k in known}
        required = set(known)
        if not required.issubset(data):
            return None
        try:
            return cls(**data)
        except (TypeError, ValueError):
            return None


@dataclass
class ClaimPayload:
    project: str
    backend: str
    user_id: str
    homeserver: str
    access_token: str
    device_id: str
    token_expires_at: Optional[float]

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "ok": True,
            "project": self.project,
            "backend": self.backend,
            "user_id": self.user_id,
            "homeserver": self.homeserver,
            "access_token": self.access_token,
            "device_id": self.device_id,
            "token_expires_at": self.token_expires_at,
        }
