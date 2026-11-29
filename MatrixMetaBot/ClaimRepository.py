"""Project/Claim 持久化：key 布局、事务与领域操作。"""

from __future__ import annotations

from typing import Any, Optional

from .AuditLog import AuditLog
from .models import (
    STATUS_ACTIVE,
    ClaimError,
    ClaimRecord,
    ProjectRecord,
)

PREFIX = "MatrixMetaBot:"
PROJECT_PREFIX = PREFIX + "project:"
CLAIM_PREFIX = PREFIX + "claim:"
ROOM_PREFIX = PREFIX + "room:"


class ClaimRepository:
    """Project/Claim/Control Room/审计的持久化接口。

    调用方使用领域操作，不直接接触 key 前缀或 storage 事务。
    """

    def __init__(self, storage: Any, logger: Any):
        self.storage = storage
        self.logger = logger
        self._audit = AuditLog(storage)

    async def _get(self, key: str) -> Any:
        return await self.storage.aget(key)

    async def _set(self, key: str, value: Any) -> None:
        await self.storage.aset(key, value)

    async def _delete(self, key: str) -> None:
        await self.storage.adelete(key)

    # ------------------------------------------------------------ Project
    async def get_project(self, project: str) -> Optional[ProjectRecord]:
        return ProjectRecord.from_dict(await self._get(PROJECT_PREFIX + project))

    async def save_project(self, record: ProjectRecord) -> None:
        await self._set(PROJECT_PREFIX + record.project, record.to_dict())

    async def delete_project(self, project: str) -> None:
        await self._delete(PROJECT_PREFIX + project)

    async def list_projects(self) -> list[ProjectRecord]:
        keys = await self.storage.aget_all_keys()
        result: list[ProjectRecord] = []
        for key in keys or []:
            if not str(key).startswith(PROJECT_PREFIX):
                continue
            record = ProjectRecord.from_dict(await self._get(str(key)))
            if record is not None:
                result.append(record)
        result.sort(key=lambda item: item.created_at)
        return result

    # ------------------------------------------------------------ Claim
    async def get_claim(self, code_hash: str) -> Optional[ClaimRecord]:
        return ClaimRecord.from_dict(await self._get(CLAIM_PREFIX + code_hash))

    async def save_claim(self, claim: ClaimRecord) -> None:
        await self._set(CLAIM_PREFIX + claim.code_hash, claim.to_dict())

    async def delete_claim(self, code_hash: str) -> None:
        await self._delete(CLAIM_PREFIX + code_hash)

    async def list_claims(self) -> list[ClaimRecord]:
        keys = await self.storage.aget_all_keys()
        result: list[ClaimRecord] = []
        for key in keys or []:
            if not str(key).startswith(CLAIM_PREFIX):
                continue
            claim = ClaimRecord.from_dict(await self._get(str(key)))
            if claim is not None:
                result.append(claim)
        return result

    async def save_issued_claim(
        self,
        record: ProjectRecord,
        claim: ClaimRecord,
        *,
        old_code_hash: Optional[str] = None,
    ) -> None:
        """原子地替换旧 Claim、写入新 Claim，并把 Project 标记为 active。"""
        if old_code_hash is None:
            old_code_hash = record.claim_hash
        async with self.storage.atransaction():
            if old_code_hash:
                await self.delete_claim(old_code_hash)
            await self.save_claim(claim)
            record.claim_hash = claim.code_hash
            record.claim_expires_at = claim.expires_at
            record.status = STATUS_ACTIVE
            await self.save_project(record)

    async def consume_claim(
        self,
        code_hash: str,
        now: float,
        *,
        expected_token_enc: Optional[str] = None,
    ) -> tuple[ProjectRecord, ClaimRecord]:
        """校验并原子消费 Claim，返回消费前的 Project 与 Claim。"""
        claim = await self.get_claim(code_hash)
        if claim is None:
            raise ClaimError("claim not found", code="claim_invalid")
        project = await self.get_project(claim.project)
        if project is None:
            await self.delete_claim(code_hash)
            raise ClaimError("project not found", code="claim_invalid")
        if project.claim_hash != code_hash:
            # 被新 Claim 取代的旧记录，Token 已被 issue 流程回收。
            await self.delete_claim(code_hash)
            raise ClaimError("claim is no longer active", code="claim_invalid")
        if project.status != STATUS_ACTIVE:
            # 不要静默删除 Claim：让 cleanup 回收可能仍有效的 Token。
            claim.expires_at = now
            await self.save_claim(claim)
            raise ClaimError("project is not active", code="claim_invalid")
        if claim.expires_at <= now:
            raise ClaimError("claim expired", code="claim_invalid")
        if claim.token_expires_at and claim.token_expires_at <= now:
            raise ClaimError("token expired", code="claim_invalid")
        if expected_token_enc is not None and claim.token_enc != expected_token_enc:
            raise ClaimError("claim changed", code="claim_invalid")

        async with self.storage.atransaction():
            fresh_claim = await self.get_claim(code_hash)
            fresh_project = await self.get_project(claim.project)
            if (
                fresh_claim is None
                or fresh_project is None
                or fresh_project.status != STATUS_ACTIVE
                or fresh_project.claim_hash != code_hash
                or fresh_claim.expires_at <= now
                or (
                    fresh_claim.token_expires_at
                    and fresh_claim.token_expires_at <= now
                )
                or (
                    expected_token_enc is not None
                    and fresh_claim.token_enc != expected_token_enc
                )
            ):
                raise ClaimError("claim consumed", code="claim_invalid")
            await self.delete_claim(code_hash)
            fresh_project.claim_hash = ""
            fresh_project.claim_expires_at = 0.0
            fresh_project.last_claimed_at = now
            fresh_project.last_error = ""
            await self.save_project(fresh_project)
            return fresh_project, fresh_claim

    async def expire_claim(self, claim: ClaimRecord, now: float) -> None:
        claim.expires_at = now
        await self.save_claim(claim)

    async def clear_claim(self, record: ProjectRecord) -> None:
        """原子清理 Project 的 Claim 引用并保存 Project。"""
        async with self.storage.atransaction():
            if record.claim_hash:
                await self.delete_claim(record.claim_hash)
            record.claim_hash = ""
            record.claim_expires_at = 0.0
            await self.save_project(record)

    async def delete_project_and_claim(
        self,
        project: str,
        claim_hash: str = "",
    ) -> None:
        async with self.storage.atransaction():
            if claim_hash:
                await self.delete_claim(claim_hash)
            await self.delete_project(project)

    # ------------------------------------------------------------ Control Room
    async def get_room(self, creator: str) -> dict[str, Any]:
        raw = await self._get(ROOM_PREFIX + creator)
        return raw if isinstance(raw, dict) else {}

    async def save_room(self, creator: str, room: dict[str, Any]) -> None:
        await self._set(ROOM_PREFIX + creator, room)

    async def delete_room(self, creator: str) -> None:
        await self._delete(ROOM_PREFIX + creator)

    # ------------------------------------------------------------ Audit
    async def append_audit(self, entry: dict[str, Any]) -> None:
        try:
            await self._audit.append(entry)
        except Exception as exc:
            try:
                self.logger.warning(f"审计写入失败: {exc}")
            except Exception:
                pass

    async def get_audit(self, limit: int = 20) -> list[dict[str, Any]]:
        return await self._audit.entries(limit)
