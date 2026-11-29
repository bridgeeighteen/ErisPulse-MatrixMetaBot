"""Synapse 与 MAS 两套 provisioning 后端。"""

from __future__ import annotations

import base64
import re
from contextlib import asynccontextmanager
from typing import AsyncIterator
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Optional, Protocol
from urllib.parse import quote

from .MatrixClient import MatrixHTTP
from .ProvisioningPolicy import ProvisioningPolicy
from .models import (
    BackendError,
    BackendUser,
    ConfigError,
    IssuedToken,
    MatrixHTTPError,
    ProjectRecord,
    TempToken,
)

_DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9-]{10,}$")


def _iso_to_ts(value: Any) -> Optional[float]:
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _http_status(result: dict[str, Any]) -> int:
    try:
        return int(result.get("http_status") or 0)
    except (TypeError, ValueError):
        return 0


@asynccontextmanager
async def temporary_credentials(
    backend: Any,
    record: ProjectRecord,
    *,
    logger: Any = None,
) -> AsyncIterator[TempToken]:
    """把后端临时凭证的 mint/revoke 配对收在一个 seam 内。"""
    temp = await backend.mint_profile_token(record)
    try:
        yield temp
    finally:
        try:
            await backend.revoke_profile_token(temp)
        except Exception as exc:
            if logger is not None:
                try:
                    logger.warning(f"注销临时会话失败: {exc}")
                except Exception:
                    pass


async def _discover_admin_user(adapter: Any, account_name: str) -> tuple[str, str]:
    """通过 MatrixAdapter 确认管理员账户并返回 (MXID, server_name)。"""
    try:
        result = await adapter.call_api(
            "/_matrix/client/v3/account/whoami",
            method="GET",
            account_id=account_name,
        )
    except Exception as exc:
        raise BackendError(
            f"Matrix whoami failed: {exc}",
            code="backend_whoami_failed",
        ) from exc
    data = result.get("data") if isinstance(result, dict) else None
    if (
        not isinstance(result, dict)
        or result.get("status") != "ok"
        or not isinstance(data, dict)
        or not data.get("user_id")
    ):
        message = result.get("message", "") if isinstance(result, dict) else ""
        raise BackendError(
            f"Matrix whoami failed: {message}",
            code="backend_whoami_failed",
        )
    user_id = str(data["user_id"])
    if ":" not in user_id:
        raise BackendError(
            f"invalid Matrix user ID: {user_id}",
            code="backend_whoami_failed",
        )
    return user_id, user_id.split(":", 1)[1]


class ProvisionBackend(Protocol):
    name: str
    server_name: str

    async def prepare(self) -> None: ...

    async def find_user(self, localpart: str, user_id: str) -> Optional[BackendUser]: ...

    async def create_user(self, localpart: str, user_id: str) -> BackendUser: ...

    async def issue_token(self, record: ProjectRecord) -> IssuedToken: ...

    async def revoke_token(self, record: ProjectRecord) -> None: ...

    async def mint_profile_token(self, record: ProjectRecord) -> TempToken: ...

    async def revoke_profile_token(self, temp: TempToken) -> None: ...

    async def deactivate_user(self, record: ProjectRecord) -> None: ...


class SynapseBackend:
    """原生 Synapse Admin API 后端。"""

    name = "synapse"

    def __init__(
        self,
        sdk: Any,
        adapter: Any,
        account_name: str,
        policy: ProvisioningPolicy,
        http: MatrixHTTP,
    ):
        self.sdk = sdk
        self.adapter = adapter
        self.account_name = account_name
        self.policy = policy
        self.http = http
        self.server_name = ""
        self._self_user_id = ""
        self._ready = False

    async def prepare(self) -> None:
        self._self_user_id, self.server_name = await _discover_admin_user(
            self.adapter, self.account_name
        )
        try:
            await self._admin_call(
                "GET", f"/_synapse/admin/v2/users/{quote(self._self_user_id, safe='')}"
            )
        except BackendError as exc:
            if exc.code in ("synapse_admin_required", "backend_not_found"):
                raise BackendError(
                    "Synapse Admin API check failed. The meta-bot account must be a "
                    "Synapse admin; if this homeserver uses MAS, set backend='mas'.",
                    code="synapse_admin_required",
                ) from exc
            raise
        self._ready = True

    async def _admin_call(
        self,
        method: str,
        path: str,
        body: Optional[dict[str, Any]] = None,
        *,
        allow_404: bool = False,
        return_status: bool = False,
    ) -> Any:
        kwargs = dict(body or {})
        try:
            result = await self.adapter.call_api(
                path, method=method, account_id=self.account_name, **kwargs
            )
        except Exception as exc:
            raise BackendError(
                f"Synapse Admin API request failed: {exc}",
                code="backend_unavailable",
            ) from exc
        status = result.get("status")
        http_status = _http_status(result)
        if status == "ok":
            data = result.get("data", result)
            return (data, http_status) if return_status else data
        if allow_404 and http_status == 404:
            return None
        message = str(result.get("message") or "Synapse Admin API request failed")
        if http_status in (401, 403):
            code = "synapse_admin_required"
        elif http_status == 404:
            code = "backend_not_found"
        elif http_status == 409:
            code = "backend_conflict"
        else:
            code = "backend_unavailable"
        raise BackendError(message, code=code, params={"status": http_status})

    async def find_user(self, localpart: str, user_id: str) -> Optional[BackendUser]:
        data = await self._admin_call(
            "GET",
            f"/_synapse/admin/v2/users/{quote(user_id, safe='')}",
            allow_404=True,
        )
        if not isinstance(data, dict):
            return None
        return BackendUser(
            user_id=str(data.get("name") or user_id),
            localpart=localpart,
            backend_ref=str(data.get("name") or user_id),
            is_admin=bool(data.get("admin")),
        )

    async def create_user(self, localpart: str, user_id: str) -> BackendUser:
        started = time.time()
        # Synapse 的 PUT /users 是 upsert。这里不设置密码，避免在极小概率的
        # 并发同名竞态中改掉一个已存在用户的凭据；随后用响应状态和 creation_ts
        # 判断是否误改了已有账号。
        try:
            _, http_status = await self._admin_call(
                "PUT",
                f"/_synapse/admin/v2/users/{quote(user_id, safe='')}",
                {"user_type": "bot"},
                return_status=True,
            )
        except BackendError as exc:
            if (
                exc.code == "backend_conflict"
                or "M_USER_IN_USE" in str(exc)
                or "already" in str(exc).lower()
            ):
                raise BackendError(
                    str(exc),
                    code="localpart_taken",
                    params={"user_id": user_id},
                ) from exc
            raise
        # PUT /users 是 upsert：201 表示新建，200 表示修改了已有账号。
        if http_status == 200:
            raise BackendError(
                f"user already existed before create: {user_id}",
                code="localpart_taken",
                params={"user_id": user_id},
            )
        data = await self._admin_call(
            "GET",
            f"/_synapse/admin/v2/users/{quote(user_id, safe='')}",
            allow_404=True,
        )
        if not isinstance(data, dict):
            raise BackendError(
                "user created but cannot be read back",
                code="backend_readback_failed",
            )
        creation_ts = data.get("creation_ts")
        if isinstance(creation_ts, (int, float)):
            # Synapse 不同接口的 creation_ts 可能是秒或毫秒；统一成毫秒。
            created_ms = float(creation_ts)
            if created_ms < 10_000_000_000:
                created_ms *= 1000.0
            # 允许少量时钟/请求耗时误差。
            if created_ms < (started - 5.0) * 1000.0:
                raise BackendError(
                    f"user already existed before create: {user_id}",
                    code="localpart_taken",
                    params={"user_id": user_id},
                )
        if bool(data.get("admin")):
            try:
                await self._admin_call(
                    "POST",
                    f"/_synapse/admin/v1/deactivate/{quote(user_id, safe='')}",
                    {"erase": False},
                    allow_404=True,
                )
            except BackendError:
                pass
            raise BackendError(
                "refusing to continue: created user is an admin",
                code="admin_user_created",
            )
        return BackendUser(
            user_id=str(data.get("name") or user_id),
            localpart=localpart,
            backend_ref=str(data.get("name") or user_id),
            is_admin=False,
        )

    async def _list_devices(self, user_id: str) -> list[str]:
        data = await self._admin_call(
            "GET",
            f"/_synapse/admin/v2/users/{quote(user_id, safe='')}/devices",
            allow_404=True,
        )
        if not isinstance(data, dict):
            return []
        devices = data.get("devices")
        if not isinstance(devices, list):
            return []
        result = []
        for item in devices:
            if isinstance(item, dict) and item.get("device_id"):
                result.append(str(item["device_id"]))
        return result

    async def _delete_devices(self, user_id: str, device_ids: list[str]) -> None:
        ids = [d for d in dict.fromkeys(device_ids) if d]
        if not ids:
            return
        await self._admin_call(
            "POST",
            f"/_synapse/admin/v2/users/{quote(user_id, safe='')}/delete_devices",
            {"devices": ids},
            allow_404=True,
        )

    async def _delete_other_devices(self, user_id: str, keep: str) -> None:
        devices = await self._list_devices(user_id)
        await self._delete_devices(user_id, [d for d in devices if d != keep])

    async def issue_token(self, record: ProjectRecord) -> IssuedToken:
        user_id = record.user_id
        device_id = record.device_id or f"META-{secrets.token_hex(8).upper()}"
        password = secrets.token_urlsafe(32)
        await self._admin_call(
            "PUT",
            f"/_synapse/admin/v2/users/{quote(user_id, safe='')}",
            {"password": password, "logout_devices": True},
        )
        await self._delete_other_devices(user_id, device_id)
        try:
            payload = await self.http.login(
                user_id,
                password,
                device_id,
                f"MatrixMetaBot project {record.project}",
            )
        except MatrixHTTPError:
            # 极端情况下旧设备状态阻止复用；删掉项目设备再登录一次。
            await self._delete_devices(user_id, [device_id])
            payload = await self.http.login(
                user_id,
                password,
                device_id,
                f"MatrixMetaBot project {record.project}",
            )
        token = str(payload.get("access_token") or "")
        if not token:
            raise BackendError(
                "login succeeded without access_token",
                code="backend_token_missing",
            )
        expires_at = None
        expires_ms = payload.get("expires_in_ms")
        if isinstance(expires_ms, (int, float)) and expires_ms > 0:
            expires_at = time.time() + float(expires_ms) / 1000.0
        return IssuedToken(
            access_token=token,
            token_ref=device_id,
            device_id=str(payload.get("device_id") or device_id),
            expires_at=expires_at,
        )

    async def revoke_token(self, record: ProjectRecord) -> None:
        user_id = record.user_id
        password = secrets.token_urlsafe(32)
        await self._admin_call(
            "PUT",
            f"/_synapse/admin/v2/users/{quote(user_id, safe='')}",
            {"password": password, "logout_devices": True},
            allow_404=True,
        )
        devices = await self._list_devices(user_id)
        await self._delete_devices(user_id, devices)

    async def mint_profile_token(self, record: ProjectRecord) -> TempToken:
        ttl = self.policy.profile_token_ttl_seconds
        data = await self._admin_call(
            "POST",
            f"/_synapse/admin/v1/users/{quote(record.user_id, safe='')}/login",
            {"valid_until_ms": int((time.time() + ttl) * 1000)},
        )
        token = str((data or {}).get("access_token") or "")
        if not token:
            raise BackendError(
                "admin login-as-user returned no token",
                code="backend_temp_token_missing",
            )
        return TempToken(access_token=token, token_ref="logout", kind="logout")

    async def revoke_profile_token(self, temp: TempToken) -> None:
        await self.http.logout(temp.access_token, strict=True)

    async def deactivate_user(self, record: ProjectRecord) -> None:
        await self._admin_call(
            "POST",
            f"/_synapse/admin/v1/deactivate/{quote(record.user_id, safe='')}",
            {"erase": False},
            allow_404=True,
        )


class MasBackend:
    """MAS Admin API 后端（personal sessions）。"""

    name = "mas"

    def __init__(
        self,
        sdk: Any,
        adapter: Any,
        account_name: str,
        policy: ProvisioningPolicy,
        http: MatrixHTTP,
    ):
        self.sdk = sdk
        self.adapter = adapter
        self.account_name = account_name
        self.policy = policy
        self.mas = policy.mas
        self.http = http
        self.server_name = ""
        self._admin_token_value = ""
        self._admin_token_expiry = 0.0
        self._scope_index = 0
        self._ready = False

    @property
    def _base(self) -> str:
        return (self.mas.base_url or "").rstrip("/")

    async def prepare(self) -> None:
        _, self.server_name = await _discover_admin_user(
            self.adapter, self.account_name
        )
        try:
            await self._admin_request(
                "GET", "/users", params={"page[first]": "1"}
            )
        except BackendError as exc:
            if exc.code in (
                "backend_config_incomplete",
                "client_unavailable",
                "backend_auth_failed",
            ):
                raise
            raise BackendError(
                str(exc),
                code="mas_admin_unavailable",
            ) from exc
        self._ready = True

    async def _admin_token(self, force: bool = False) -> str:
        now = time.time()
        if not force and self._admin_token_value and now < self._admin_token_expiry:
            return self._admin_token_value
        if not self.policy.mas_configured:
            raise ConfigError(
                "MAS backend is selected but [MatrixMetaBot.mas] is incomplete",
                code="backend_config_incomplete",
            )
        client = getattr(self.sdk, "client", None)
        if client is None:
            raise BackendError(
                "ErisPulse client is unavailable",
                code="client_unavailable",
            )
        token_url = f"{self._base}/oauth2/token"
        headers = {"Accept": "application/json"}
        data = {
            "grant_type": "client_credentials",
            "scope": self.mas.admin_scope or "urn:mas:admin",
        }
        auth_method = (self.mas.client_auth_method or "basic").lower()
        if auth_method in ("post", "client_secret_post"):
            data["client_id"] = self.mas.client_id
            data["client_secret"] = self.mas.client_secret
        else:
            raw = f"{self.mas.client_id}:{self.mas.client_secret}".encode("utf-8")
            headers["Authorization"] = "Basic " + base64.b64encode(raw).decode("ascii")
        resp = await client.post(
            token_url,
            data=data,
            headers=headers,
            timeout=self.mas.request_timeout,
            max_retries=0,
        )
        try:
            payload = await resp.json()
        except Exception:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        if resp.status < 200 or resp.status >= 300:
            message = payload.get("error") or ""
            raise BackendError(
                f"MAS token request failed: HTTP {resp.status} {message}".strip(),
                code="mas_auth_failed",
                params={"status": resp.status},
            )
        token = str((payload or {}).get("access_token") or "")
        if not token:
            raise BackendError(
                "MAS token response has no access_token",
                code="backend_token_missing",
            )
        try:
            expires_in = float((payload or {}).get("expires_in") or 3600)
        except (TypeError, ValueError):
            expires_in = 3600.0
        self._admin_token_value = token
        # 提前刷新，但不要把短寿命 Token 缓存到过期之后。
        refresh_margin = min(60.0, expires_in * 0.1)
        self._admin_token_expiry = now + max(1.0, expires_in - refresh_margin)
        return token

    async def _admin_request(
        self,
        method: str,
        path: str,
        body: Optional[dict[str, Any]] = None,
        *,
        params: Optional[dict[str, Any]] = None,
        allow_404: bool = False,
        allow_conflict: bool = False,
        _retry: bool = True,
    ) -> Any:
        client = getattr(self.sdk, "client", None)
        if client is None:
            raise BackendError(
                "ErisPulse client is unavailable",
                code="client_unavailable",
            )
        token = await self._admin_token()
        url = f"{self._base}/api/admin/v1{path}"
        upper = method.upper()
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
        }
        if upper != "GET":
            headers["Content-Type"] = "application/json"
        kwargs: dict[str, Any] = {
            "headers": headers,
            "timeout": self.mas.request_timeout,
            "max_retries": 0,
        }
        if upper == "GET":
            resp = await client.get(url, params=params, **kwargs)
        elif upper == "PUT":
            resp = await client.put(url, json=body or {}, **kwargs)
        else:
            resp = await client.post(url, json=body or {}, **kwargs)
        try:
            payload = await resp.json()
        except Exception:
            payload = {}
        if resp.status == 401 and _retry:
            await self._admin_token(force=True)
            return await self._admin_request(
                method,
                path,
                body,
                params=params,
                allow_404=allow_404,
                allow_conflict=allow_conflict,
                _retry=False,
            )
        if allow_404 and resp.status == 404:
            return None
        if allow_conflict and resp.status == 409:
            return payload
        if resp.status < 200 or resp.status >= 300:
            titles = []
            if isinstance(payload, dict):
                for item in payload.get("errors") or []:
                    if isinstance(item, dict) and item.get("title"):
                        titles.append(str(item["title"]))
            message = "; ".join(titles) or f"MAS Admin API HTTP {resp.status}"
            if resp.status == 400:
                code = "mas_request_rejected"
            elif resp.status in (401, 403):
                code = "backend_auth_failed"
            elif resp.status == 404:
                code = "backend_not_found"
            elif resp.status == 409:
                code = "backend_conflict"
            else:
                code = "backend_unavailable"
            raise BackendError(
                f"MAS Admin API {method} {path} failed: {message}",
                code=code,
                params={"status": resp.status},
            )
        return payload if isinstance(payload, dict) else {}

    async def find_user(self, localpart: str, user_id: str) -> Optional[BackendUser]:
        payload = await self._admin_request(
            "GET", f"/users/by-username/{quote(localpart, safe='')}", allow_404=True
        )
        if not isinstance(payload, dict):
            return None
        data = payload.get("data") or {}
        if not isinstance(data, dict):
            return None
        attrs = data.get("attributes")
        if not isinstance(attrs, dict):
            attrs = {}
        username = str(attrs.get("username") or localpart)
        return BackendUser(
            user_id=f"@{username}:{self.server_name}",
            localpart=username,
            backend_ref=str(data.get("id") or ""),
            is_admin=bool(attrs.get("admin")),
        )

    async def create_user(self, localpart: str, user_id: str) -> BackendUser:
        try:
            payload = await self._admin_request(
                "POST",
                "/users",
                {
                    "username": localpart,
                    "skip_homeserver_check": bool(self.mas.skip_homeserver_check),
                },
            )
        except BackendError as exc:
            if exc.code == "backend_conflict":
                raise BackendError(
                    str(exc),
                    code="localpart_taken",
                    params={"user_id": user_id},
                ) from exc
            raise
        data = (payload or {}).get("data") or {}
        if not isinstance(data, dict):
            data = {}
        attrs = data.get("attributes")
        if not isinstance(attrs, dict):
            attrs = {}
        backend_ref = str(data.get("id") or "")
        if not backend_ref:
            raise BackendError(
                "MAS user response has no ULID",
                code="mas_user_id_missing",
            )
        if attrs.get("admin"):
            try:
                await self._admin_request(
                    "POST",
                    f"/users/{quote(backend_ref, safe='')}/deactivate",
                    {"skip_erase": True},
                    allow_404=True,
                )
            except BackendError:
                pass
            raise BackendError(
                "refusing to continue: MAS user is admin",
                code="admin_user_created",
            )
        username = str(attrs.get("username") or localpart)
        return BackendUser(
            user_id=f"@{username}:{self.server_name}",
            localpart=username,
            backend_ref=backend_ref,
            is_admin=False,
        )

    def _validate_device_id(self, device_id: str) -> None:
        if not _DEVICE_ID_RE.fullmatch(device_id or ""):
            raise ConfigError(
                "MAS device ID must contain only a-z, A-Z, 0-9 and -, and be at least 10 chars",
                code="mas_device_id_invalid",
            )

    def _scope_candidates(self, device_id: str) -> list[str]:
        self._validate_device_id(device_id)
        templates = [self.mas.scope_template, self.mas.scope_template_legacy]
        values: list[str] = []
        for template in templates:
            text = str(template or "").strip()
            if not text:
                continue
            if "{device_id}" not in text:
                raise ConfigError(
                    "MAS scope template must contain {device_id}",
                    code="mas_scope_template_invalid",
                )
            value = text.format(device_id=device_id)
            if value not in values:
                values.append(value)
        if not values:
            raise ConfigError(
                "no MAS scope template configured",
                code="mas_scope_template_missing",
            )
        if 0 <= self._scope_index < len(values):
            idx = self._scope_index
            values = [values[idx]] + values[:idx] + values[idx + 1 :]
        return values

    def _expires_in(self, ttl_seconds: float) -> Optional[int]:
        if ttl_seconds and ttl_seconds > 0:
            return max(1, int(ttl_seconds))
        return None

    def _parse_session(
        self, payload: dict[str, Any], device_id: str
    ) -> IssuedToken:
        data = (payload or {}).get("data") or {}
        if not isinstance(data, dict):
            data = {}
        attrs = data.get("attributes")
        if not isinstance(attrs, dict):
            attrs = {}
        token = str(
            attrs.get("access_token")
            or data.get("access_token")
            or (payload or {}).get("access_token")
            or ""
        )
        session_id = str(data.get("id") or "")
        if not token or not session_id:
            raise BackendError(
                "MAS personal session response is missing token or session ID",
                code="backend_token_missing",
            )
        return IssuedToken(
            access_token=token,
            token_ref=session_id,
            device_id=device_id,
            expires_at=_iso_to_ts(attrs.get("expires_at")),
        )

    async def _create_session(
        self,
        record: ProjectRecord,
        *,
        human_name: str,
        ttl_seconds: float,
    ) -> IssuedToken:
        device_id = record.device_id
        expires_in = self._expires_in(ttl_seconds)
        last_error: Optional[BackendError] = None
        for index, scope in enumerate(self._scope_candidates(device_id)):
            body: dict[str, Any] = {
                "actor_user_id": record.backend_user_ref,
                "human_name": human_name[:255],
                "scope": scope,
            }
            if expires_in is not None:
                body["expires_in"] = expires_in
            try:
                payload = await self._admin_request("POST", "/personal-sessions", body)
            except BackendError as exc:
                last_error = exc
                if exc.code == "mas_request_rejected" or "scope" in str(exc).lower():
                    continue
                raise
            self._scope_index = index
            return self._parse_session(payload, device_id)
        raise BackendError(
            f"MAS rejected all configured scope combinations: {last_error}",
            code="mas_scope_invalid",
        ) from last_error

    async def issue_token(self, record: ProjectRecord) -> IssuedToken:
        ttl_days = self.policy.project_token_ttl_days
        ttl_seconds = ttl_days * 86400 if ttl_days > 0 else 0
        if record.token_ref:
            body: dict[str, Any] = {}
            expires_in = self._expires_in(ttl_seconds)
            if expires_in is not None:
                body["expires_in"] = expires_in
            try:
                payload = await self._admin_request(
                    "POST",
                    f"/personal-sessions/{quote(record.token_ref, safe='')}/regenerate",
                    body,
                )
                return self._parse_session(payload, record.device_id)
            except BackendError as exc:
                # 404/409：session 已不存在或已被吊销。
                # 422：MAS 明确拒绝恢复已失效的 session，应改为新建。
                # 403：session 不属于当前 admin client（例如 client 已轮换），
                #      也改为在 current client 下新建 session。
                if exc.code not in (
                    "backend_not_found",
                    "backend_conflict",
                    "backend_token_missing",
                ) and exc.params.get("status") not in (403, 422):
                    raise
        return await self._create_session(
            record,
            human_name=f"MatrixMetaBot project {record.project}",
            ttl_seconds=ttl_seconds,
        )

    async def _revoke_session(self, session_id: str) -> None:
        if not session_id:
            return
        await self._admin_request(
            "POST",
            f"/personal-sessions/{quote(session_id, safe='')}/revoke",
            {},
            allow_404=True,
            allow_conflict=True,
        )

    async def revoke_token(self, record: ProjectRecord) -> None:
        had_ref = bool(record.token_ref)
        if record.token_ref:
            await self._revoke_session(record.token_ref)
        # 额外吊销该 bot 的全部 active personal session：
        # - 覆盖 token_ref 丢失/旧记录
        # - 清掉资料修改遗留的临时 session
        if not record.backend_user_ref:
            return
        try:
            payload = await self._admin_request(
                "GET",
                "/personal-sessions",
                params={
                    "filter[actor_user]": record.backend_user_ref,
                    "filter[status]": "active",
                    "page[first]": "100",
                },
            )
        except BackendError:
            if had_ref:
                return
            raise
        data = (payload or {}).get("data")
        if not isinstance(data, list):
            return
        for item in data:
            if isinstance(item, dict) and item.get("id"):
                await self._revoke_session(str(item["id"]))

    async def mint_profile_token(self, record: ProjectRecord) -> TempToken:
        ttl = self.policy.profile_token_ttl_seconds
        issued = await self._create_session(
            record,
            human_name=f"MatrixMetaBot profile {record.project}",
            ttl_seconds=ttl,
        )
        return TempToken(
            access_token=issued.access_token,
            token_ref=issued.token_ref,
            kind="mas-session",
        )

    async def revoke_profile_token(self, temp: TempToken) -> None:
        await self._revoke_session(temp.token_ref)

    async def deactivate_user(self, record: ProjectRecord) -> None:
        try:
            await self.revoke_token(record)
        except BackendError:
            pass
        if not record.backend_user_ref:
            return
        await self._admin_request(
            "POST",
            f"/users/{quote(record.backend_user_ref, safe='')}/deactivate",
            {"skip_erase": True},
            allow_404=True,
        )


def select_backend(
    sdk: Any,
    adapter: Any,
    account_name: str,
    policy: ProvisioningPolicy,
    http: MatrixHTTP,
) -> ProvisionBackend:
    mode = policy.backend
    if mode == "auto":
        if policy.mas_configured:
            mode = "mas"
        elif policy.mas_partial:
            raise ConfigError(
                "MAS config is partial; fill base_url, client_id and client_secret",
                code="backend_config_incomplete",
            )
        else:
            mode = "synapse"
    if mode == "mas":
        if not policy.mas_configured:
            raise ConfigError(
                "MAS backend requested but config is incomplete",
                code="backend_config_incomplete",
            )
        return MasBackend(sdk, adapter, account_name, policy, http)
    return SynapseBackend(sdk, adapter, account_name, policy, http)
