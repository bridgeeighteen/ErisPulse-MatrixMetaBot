"""项目生命周期、Claim 与审计。"""

from __future__ import annotations

import asyncio
import re
import secrets
import time
import unicodedata
from typing import Any, Awaitable, Callable, Optional

from .Backends import temporary_credentials
from .ClaimRepository import ClaimRepository
from .ClaimVault import TokenVault, generate_code, hash_code
from .ProvisioningPolicy import ProvisioningPolicy
from .models import (
    STATUS_INCOMPLETE,
    STATUS_PROVISIONING,
    STATUS_REVOKED,
    BackendError,
    ClaimError,
    ClaimPayload,
    ClaimRecord,
    ProjectRecord,
    ProvisionError,
)

_PROJECT_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_LOCALPART_RE = re.compile(r"^[a-z0-9][a-z0-9._=-]*bot$")
_MXID_RE = re.compile(r"^@[^:\s]+:[^\s]+$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")

def normalize_project(value: str) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).strip().lower()
    if not _PROJECT_RE.fullmatch(text):
        raise ProvisionError(
            f"invalid project key: {value!r}",
            code="invalid_project",
        )
    return text


def localpart_for(project: str, suffix: str) -> str:
    suffix = (suffix or "_bot").strip().lower()
    if not suffix.endswith("bot") or not re.fullmatch(r"[a-z0-9._=-]+", suffix):
        raise ProvisionError(
            "localpart suffix must end with 'bot' and contain only a-z0-9._=-",
            code="invalid_suffix",
        )
    localpart = project if project.endswith("bot") else project + suffix
    if not _LOCALPART_RE.fullmatch(localpart) or len(localpart) > 255:
        raise ProvisionError(
            f"invalid localpart: {localpart!r}",
            code="invalid_localpart",
        )
    return localpart


def validate_display_name(value: str) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 100 or _CONTROL_RE.search(text):
        raise ProvisionError(
            "invalid display name",
            code="invalid_display_name",
        )
    return text


def validate_mxid(value: str) -> str:
    text = str(value or "").strip()
    if not _MXID_RE.fullmatch(text):
        raise ProvisionError(
            f"invalid Matrix user ID: {value!r}",
            code="invalid_owner",
        )
    return text


def server_of_mxid(value: str) -> str:
    return value.split(":", 1)[1]


def generate_device_id() -> str:
    # MAS scope 限制：只允许 a-z A-Z 0-9 -，至少 10 字符。
    return "META-" + secrets.token_hex(8).upper()


class Provisioner:
    """与后端无关的项目生命周期编排。"""

    def __init__(
        self,
        sdk: Any,
        logger: Any,
        policy_getter: Callable[[], ProvisioningPolicy],
        backend_getter: Callable[[], Awaitable[Any]],
        matrix_http_getter: Callable[[], Any],
        vault_getter: Callable[[], TokenVault],
        *,
        storage: Any = None,
        clock: Callable[[], float] = time.time,
    ):
        self.sdk = sdk
        self.logger = logger
        self._policy_getter = policy_getter
        self._backend_getter = backend_getter
        self._matrix_http_getter = matrix_http_getter
        self._vault_getter = vault_getter
        self.store = ClaimRepository(storage or sdk.storage, logger)
        self._clock = clock
        self._locks: dict[str, asyncio.Lock] = {}

    # ------------------------------------------------------------ 基础
    def _policy(self) -> ProvisioningPolicy:
        return self._policy_getter()

    def _now(self) -> float:
        return float(self._clock())

    def _lock(self, key: str) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        return lock

    async def _backend(self) -> Any:
        return await self._backend_getter()

    async def _backend_for(self, record: ProjectRecord) -> Any:
        backend = await self._backend()
        if getattr(backend, "name", "") != record.backend:
            raise ProvisionError(
                f"project {record.project} belongs to backend {record.backend}, "
                f"current backend is {getattr(backend, 'name', '')}",
                code="backend_mismatch",
                params={
                    "project": record.project,
                    "backend": record.backend,
                    "current": getattr(backend, "name", ""),
                },
            )
        return backend

    async def backend_for(self, record: ProjectRecord) -> Any:
        """供创建用例读取临时凭证时使用。"""
        return await self._backend_for(record)

    async def _audit(
        self,
        action: str,
        project: str,
        actor: str,
        result: str = "ok",
        detail: str = "",
    ) -> None:
        await self.store.append_audit(
            {
                "ts": self._now(),
                "action": action,
                "project": project,
                "actor": actor,
                "result": result,
                "detail": detail[:300],
            }
        )

    async def get_project(self, project: str) -> Optional[ProjectRecord]:
        return await self.store.get_project(normalize_project(project))

    async def list_projects(self, user_id: str, is_admin: bool) -> list[ProjectRecord]:
        items = await self.store.list_projects()
        if not is_admin:
            items = [item for item in items if item.creator == user_id]
        return items

    async def audit_entries(self, limit: int = 20) -> list[dict[str, Any]]:
        return await self.store.get_audit(limit)

    # ------------------------------------------------------------ 创建
    async def create(
        self,
        project: str,
        display_name: str,
        creator: str,
        actor: str,
        avatar: str = "",
        leave_auto_join_rooms: bool = False,
    ) -> tuple[ProjectRecord, str]:
        policy = self._policy()
        project = normalize_project(project)
        creator = validate_mxid(creator)
        actor = validate_mxid(actor)
        backend = await self._backend()
        server_name = str(getattr(backend, "server_name", "") or "")
        if not server_name:
            raise BackendError(
                "backend has no server_name",
                code="backend_not_ready",
            )
        if (
            server_of_mxid(creator).lower() != server_name.lower()
            and not policy.allow_remote_owners
        ):
            raise ProvisionError(
                "remote project owners are disabled",
                code="remote_owner_denied",
            )
        localpart = localpart_for(project, policy.localpart_suffix)
        if localpart in policy.reserved_localparts:
            raise ProvisionError(
                f"reserved localpart: {localpart}",
                code="reserved_localpart",
                params={"localpart": localpart},
            )
        user_id = f"@{localpart}:{server_name}"
        name = validate_display_name(display_name or project.replace("_", " ").title())
        avatar = (avatar or policy.default_avatar_mxc).strip()

        async with self._lock("project:" + project):
            if await self.store.get_project(project):
                raise ProvisionError(
                    f"project already exists: {project}",
                    code="project_exists",
                    params={"project": project},
                )
            if await backend.find_user(localpart, user_id):
                raise ProvisionError(
                    f"user already exists: {user_id}",
                    code="localpart_taken",
                    params={"user_id": user_id},
                )
            user = await backend.create_user(localpart, user_id)
            if getattr(user, "is_admin", False):
                raise ProvisionError(
                    "created user is admin",
                    code="admin_user_created",
                )
            record = ProjectRecord(
                project=project,
                backend=str(getattr(backend, "name", "")),
                server_name=server_name,
                user_id=str(getattr(user, "user_id", user_id)),
                localpart=str(getattr(user, "localpart", localpart)),
                backend_user_ref=str(getattr(user, "backend_ref", "")),
                creator=creator,
                display_name=name,
                avatar_url=avatar,
                created_by=actor,
                created_at=self._now(),
                status=STATUS_PROVISIONING,
                keep_auto_join_rooms=not leave_auto_join_rooms,
                device_id=generate_device_id(),
            )
            try:
                await self.store.save_project(record)
            except Exception:
                try:
                    await backend.deactivate_user(record)
                except Exception:
                    pass
                raise
            try:
                record, code = await self._issue_locked(record, actor)
            except Exception as exc:
                record.status = STATUS_INCOMPLETE
                record.last_error = str(exc)[:500]
                await self.store.save_project(record)
                await self._audit("create", project, actor, "failed", str(exc))
                raise
        await self._audit("create", project, actor, "ok", record.user_id)
        return record, code

    # ------------------------------------------------------------ 签发 / 领取
    async def _issue_locked(
        self, record: ProjectRecord, actor: str
    ) -> tuple[ProjectRecord, str]:
        backend = await self._backend_for(record)
        policy = self._policy()
        record.status = STATUS_PROVISIONING
        record.last_error = ""
        # 先把 provisioning 状态落盘，便于进程中断后从状态判断需要重试。
        await self.store.save_project(record)
        issued = await backend.issue_token(record)
        record.token_ref = issued.token_ref
        record.token_expires_at = issued.expires_at
        record.token_issued_at = self._now()
        record.device_id = issued.device_id or record.device_id

        # 资料设置失败不阻塞 Token 签发；记录会在下一次 issue 时重试。
        try:
            http = self._matrix_http_getter()
            mxc = await http.apply_profile(
                issued.access_token,
                record.user_id,
                record.display_name,
                record.avatar_url,
                policy.avatar_max_bytes,
            )
            if mxc:
                record.avatar_url = mxc
        except Exception as exc:
            record.last_error = f"profile: {exc}"[:500]
            try:
                self.logger.warning(f"设置 {record.project} 的资料失败: {exc}")
            except Exception:
                pass

        try:
            token_enc = self._vault_getter().encrypt(issued.access_token)
            code = generate_code()
            code_hash = hash_code(code)
            ttl_minutes = policy.claim_ttl_minutes
            now = self._now()
            expires_at = now + ttl_minutes * 60
            claim = ClaimRecord(
                code_hash=code_hash,
                project=record.project,
                backend=record.backend,
                creator=record.creator,
                token_enc=token_enc,
                user_id=record.user_id,
                device_id=record.device_id,
                homeserver=self._matrix_http_getter().homeserver,
                token_ref=record.token_ref,
                token_expires_at=record.token_expires_at,
                created_at=now,
                expires_at=expires_at,
                issued_by=actor,
            )
            # Claim 与 ProjectRecord.claim_hash 必须原子更新，否则进程中断会留下
            # “Claim 存在但项目不知道”或反之的窗口。
            await self.store.save_issued_claim(
                record,
                claim,
                old_code_hash=record.claim_hash,
            )
            return record, code
        except Exception:
            # 没有成功写入 Claim 时，立即回收刚签发的 Token。
            try:
                await backend.revoke_token(record)
            except Exception as exc:
                try:
                    self.logger.error(f"回收 {record.project} 的新 Token 失败: {exc}")
                except Exception:
                    pass
            record.token_ref = ""
            record.token_expires_at = None
            record.claim_hash = ""
            record.claim_expires_at = 0.0
            record.status = STATUS_INCOMPLETE
            await self.store.save_project(record)
            raise

    async def issue(self, project: str, actor: str) -> tuple[ProjectRecord, str]:
        project = normalize_project(project)
        actor = validate_mxid(actor)
        async with self._lock("project:" + project):
            record = await self.store.get_project(project)
            if record is None:
                raise ProvisionError(
                    f"project not found: {project}",
                    code="project_not_found",
                )
            try:
                record, code = await self._issue_locked(record, actor)
            except Exception as exc:
                record.status = STATUS_INCOMPLETE
                record.last_error = str(exc)[:500]
                await self.store.save_project(record)
                await self._audit("issue", project, actor, "failed", str(exc))
                raise
        await self._audit("issue", project, actor, "ok", record.user_id)
        return record, code

    async def claim(self, code: str) -> ClaimPayload:
        code = str(code or "").strip()
        if not code or len(code) > 200:
            raise ClaimError("invalid claim code", code="claim_invalid")
        code_hash = hash_code(code)
        first = await self.store.get_claim(code_hash)
        if first is None:
            raise ClaimError("claim not found", code="claim_invalid")
        # 与 issue/revoke/delete 串行化，避免“领取返回旧 Token 的同时被轮换”。
        async with self._lock("project:" + first.project):
            return await self._claim_locked(code_hash)

    async def _claim_locked(self, code_hash: str) -> ClaimPayload:
        now = self._now()
        claim = await self.store.get_claim(code_hash)
        if claim is None:
            raise ClaimError("claim not found", code="claim_invalid")
        try:
            token = self._vault_getter().decrypt(claim.token_enc)
        except Exception:
            # 让 cleanup 看到“已过期”，从而回收无法解密的待领取 Token。
            await self.store.expire_claim(claim, now)
            raise ClaimError("cannot decrypt claim", code="claim_invalid")

        project, claim = await self.store.consume_claim(
            code_hash,
            now,
            expected_token_enc=claim.token_enc,
        )
        await self._audit("claim", project.project, claim.creator, "ok", claim.user_id)
        return ClaimPayload(
            project=claim.project,
            backend=claim.backend,
            user_id=claim.user_id,
            homeserver=claim.homeserver,
            access_token=token,
            device_id=claim.device_id,
            token_expires_at=claim.token_expires_at,
        )

    # ------------------------------------------------------------ 吊销 / 删除
    async def revoke(self, project: str, actor: str) -> ProjectRecord:
        project = normalize_project(project)
        actor = validate_mxid(actor)
        async with self._lock("project:" + project):
            record = await self.store.get_project(project)
            if record is None:
                raise ProvisionError("project not found", code="project_not_found")
            backend = await self._backend_for(record)
            await backend.revoke_token(record)
            record.token_ref = ""
            record.token_expires_at = None
            record.status = STATUS_REVOKED
            record.last_error = ""
            await self.store.clear_claim(record)
        await self._audit("revoke", project, actor, "ok", record.user_id)
        return record

    async def delete(self, project: str, actor: str) -> ProjectRecord:
        project = normalize_project(project)
        actor = validate_mxid(actor)
        async with self._lock("project:" + project):
            record = await self.store.get_project(project)
            if record is None:
                raise ProvisionError("project not found", code="project_not_found")
            backend = await self._backend_for(record)
            # 先停用账号（吊销所有 Token），再清理本地 Claim/记录；
            # 这样即使后续存储失败，也不会留下仍然有效的凭据。
            await backend.deactivate_user(record)
            await self.store.delete_project_and_claim(project, record.claim_hash)
        await self._audit("delete", project, actor, "ok", record.user_id)
        return record

    # ------------------------------------------------------------ 资料 / 归属
    async def rename(self, project: str, name: str, actor: str) -> tuple[ProjectRecord, bool, str]:
        project = normalize_project(project)
        name = validate_display_name(name)
        async with self._lock("project:" + project):
            record = await self.store.get_project(project)
            if record is None:
                raise ProvisionError("project not found", code="project_not_found")
            record.display_name = name
            record.last_error = ""
            await self.store.save_project(record)
            applied, error = await self._apply_profile_now(record)
        await self._audit("rename", project, actor, "ok" if applied else "pending", error)
        return record, applied, error

    async def set_avatar(
        self, project: str, source: str, actor: str
    ) -> tuple[ProjectRecord, bool, str]:
        project = normalize_project(project)
        source = str(source or "").strip()
        if not (source.startswith("mxc://") or source.startswith("https://")):
            raise ProvisionError(
                "avatar must be mxc:// or https://",
                code="invalid_avatar",
            )
        async with self._lock("project:" + project):
            record = await self.store.get_project(project)
            if record is None:
                raise ProvisionError("project not found", code="project_not_found")
            record.avatar_url = source
            record.last_error = ""
            await self.store.save_project(record)
            applied, error = await self._apply_profile_now(record)
        await self._audit("avatar", project, actor, "ok" if applied else "pending", error)
        return record, applied, error

    async def _apply_profile_now(self, record: ProjectRecord) -> tuple[bool, str]:
        try:
            backend = await self._backend_for(record)
            async with temporary_credentials(
                backend,
                record,
                logger=self.logger,
            ) as temp:
                policy = self._policy()
                http = self._matrix_http_getter()
                mxc = await http.apply_profile(
                    temp.access_token,
                    record.user_id,
                    record.display_name,
                    record.avatar_url,
                    policy.avatar_max_bytes,
                )
                if mxc:
                    record.avatar_url = mxc
                record.last_error = ""
                await self.store.save_project(record)
                return True, ""
        except Exception as exc:
            record.last_error = f"profile: {exc}"[:500]
            try:
                await self.store.save_project(record)
            except Exception:
                pass
            try:
                self.logger.warning(f"应用 {record.project} 的资料失败: {exc}")
            except Exception:
                pass
            return False, str(exc)[:300]

    async def transfer(self, project: str, creator: str, actor: str) -> ProjectRecord:
        project = normalize_project(project)
        creator = validate_mxid(creator)
        record = await self.store.get_project(project)
        if record is None:
            raise ProvisionError("project not found", code="project_not_found")
        policy = self._policy()
        if (
            server_of_mxid(creator).lower() != record.server_name.lower()
            and not policy.allow_remote_owners
        ):
            raise ProvisionError(
                "remote project owners are disabled",
                code="remote_owner_denied",
            )
        async with self._lock("project:" + project):
            record = await self.store.get_project(project)
            if record is None:
                raise ProvisionError("project not found", code="project_not_found")
            record.creator = creator
            # 转移归属必须切断旧 owner 的凭据：无论当前是待领取还是已交付，
            # 都吊销当前 Token，新 owner 需要重新 issue。
            backend = await self._backend_for(record)
            await backend.revoke_token(record)
            record.token_ref = ""
            record.token_expires_at = None
            record.status = STATUS_REVOKED
            record.last_error = "ownership transferred; issue a new token"
            await self.store.clear_claim(record)
        await self._audit("transfer", project, actor, "ok", creator)
        return record

    # ------------------------------------------------------------ 清理
    async def cleanup_expired(self) -> int:
        """回收过期/无法领取的待领取 Token，返回处理数量。"""
        cleaned = 0
        now = self._now()
        for claim in await self.store.list_claims():
            token_expired = bool(claim.token_expires_at and claim.token_expires_at <= now)
            if claim.expires_at > now and not token_expired:
                continue
            async with self._lock("project:" + claim.project):
                # 在锁内重新读取，避免与 issue/claim/revoke 竞态。
                fresh = await self.store.get_claim(claim.code_hash)
                project = await self.store.get_project(claim.project)
                if fresh is None:
                    continue
                if project is None or project.claim_hash != claim.code_hash:
                    await self.store.delete_claim(claim.code_hash)
                    cleaned += 1
                    continue
                try:
                    backend = await self._backend_for(project)
                    await backend.revoke_token(project)
                except Exception as exc:
                    try:
                        self.logger.warning(f"清理 {claim.project} 的过期 Claim 失败: {exc}")
                    except Exception:
                        pass
                    continue
                project.token_ref = ""
                project.token_expires_at = None
                project.status = STATUS_REVOKED
                project.last_error = "claim expired"
                await self.store.clear_claim(project)
                await self._audit(
                    "claim_expired", claim.project, "system", "ok", "pending token revoked"
                )
                cleaned += 1
        return cleaned
