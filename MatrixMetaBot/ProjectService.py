"""授权后的项目接口：命令层只依赖这里的 owner/admin 与邀请授权决策。"""

from __future__ import annotations

from typing import Any, Optional

from .ClaimDelivery import ClaimTarget
from .CreateProjectFlow import (
    CreateProjectFlow,
    CreateProjectRequest,
    CreateProjectResult,
)
from .models import ClaimPayload, ProjectRecord, ProvisionError, Requester
from .Provisioner import Provisioner


class ProjectService:
    """把项目生命周期包在 owner/admin 与创建邀请授权之后。

    命令层不再自行判断“这个用户能不能管理这个项目”；所有读写入口都在这里
    统一返回 ``project_not_found``，避免泄露项目是否存在。创建权限由一次已接受
    的私聊邀请授予；非框架主人只能把自己创建的项目归到自己名下。
    """

    def __init__(
        self,
        provisioner: Provisioner,
        create_flow: Optional[CreateProjectFlow] = None,
    ):
        self._provisioner = provisioner
        self._create_flow = create_flow

    @staticmethod
    def _can_manage(requester: Requester, record: ProjectRecord) -> bool:
        return requester.is_admin or requester.user_id == record.creator

    @staticmethod
    def _require_admin(requester: Requester) -> None:
        if not requester.is_admin:
            raise ProvisionError("admin required", code="admin_required")

    @staticmethod
    def delete_confirmations(requester: Requester, record: ProjectRecord) -> int:
        """删除自己的项目确认一次；框架主人删除他人项目确认两次。"""
        if requester.is_admin and requester.user_id != record.creator:
            return 2
        return 1

    async def _require_project(
        self,
        requester: Requester,
        project: str,
        *,
        manage: bool = True,
    ) -> ProjectRecord:
        record = await self._provisioner.get_project(project)
        if record is None or (manage and not self._can_manage(requester, record)):
            raise ProvisionError("project not found", code="project_not_found")
        return record

    async def create(
        self,
        requester: Requester,
        request: CreateProjectRequest,
        target: ClaimTarget,
    ) -> CreateProjectResult:
        if not requester.is_admin:
            if not requester.invite_granted:
                raise ProvisionError(
                    "creating a project requires an accepted private invite",
                    code="invite_required",
                )
            if request.creator != requester.user_id:
                raise ProvisionError(
                    "only the framework master may create for another owner",
                    code="owner_flag_admin_only",
                )
        if self._create_flow is None:
            raise ProvisionError(
                "create flow is not configured",
                code="config_error",
            )
        return await self._create_flow.create(
            request,
            target,
            actor=requester.user_id,
        )

    async def list_projects(self, requester: Requester) -> list[ProjectRecord]:
        return await self._provisioner.list_projects(
            requester.user_id,
            requester.is_admin,
        )

    async def get_project(self, requester: Requester, project: str) -> ProjectRecord:
        return await self._require_project(requester, project)

    async def issue(self, requester: Requester, project: str) -> tuple[ProjectRecord, str]:
        record = await self._require_project(requester, project)
        return await self._provisioner.issue(record.project, requester.user_id)

    async def revoke(self, requester: Requester, project: str) -> ProjectRecord:
        record = await self._require_project(requester, project)
        return await self._provisioner.revoke(record.project, requester.user_id)

    async def delete(self, requester: Requester, project: str) -> ProjectRecord:
        record = await self._require_project(requester, project)
        return await self._provisioner.delete(record.project, requester.user_id)

    async def rename(
        self,
        requester: Requester,
        project: str,
        name: str,
    ) -> tuple[ProjectRecord, bool, str]:
        record = await self._require_project(requester, project)
        return await self._provisioner.rename(record.project, name, requester.user_id)

    async def set_avatar(
        self,
        requester: Requester,
        project: str,
        source: str,
    ) -> tuple[ProjectRecord, bool, str]:
        record = await self._require_project(requester, project)
        source = str(source or "").strip()
        if source.startswith("https://") and not requester.is_admin:
            raise ProvisionError(
                "project owners may only use MXC avatars",
                code="avatar_url_admin_only",
            )
        return await self._provisioner.set_avatar(
            record.project,
            source,
            requester.user_id,
        )

    async def transfer(
        self,
        requester: Requester,
        project: str,
        creator: str,
    ) -> ProjectRecord:
        self._require_admin(requester)
        record = await self._require_project(requester, project, manage=False)
        return await self._provisioner.transfer(
            record.project,
            creator,
            requester.user_id,
        )

    async def audit_entries(
        self,
        requester: Requester,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        self._require_admin(requester)
        return await self._provisioner.audit_entries(limit)

    async def claim(self, code: str) -> ClaimPayload:
        """领取是 bearer capability，不需要 Requester。"""
        return await self._provisioner.claim(code)

    async def cleanup_expired(self) -> int:
        """系统清理任务，不需要 Requester。"""
        return await self._provisioner.cleanup_expired()
