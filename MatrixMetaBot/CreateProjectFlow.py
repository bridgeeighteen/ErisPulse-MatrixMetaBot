"""项目创建用例：创建、祝贺、自动加入房间处理与领取链接投递。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from .Backends import temporary_credentials
from .ClaimDelivery import ClaimDelivery, ClaimTarget
from .DirectRoom import DirectRoom, TokenRoomGateway
from .models import ProjectRecord
from .ProvisioningPolicy import ProvisioningPolicy
from .Provisioner import Provisioner


@dataclass(frozen=True)
class CreateProjectRequest:
    project: str
    display_name: str
    creator: str
    avatar: str = ""
    leave_auto_join_rooms: bool = False


@dataclass(frozen=True)
class CreateProjectResult:
    record: ProjectRecord
    code: str
    warnings: tuple[str, ...] = ()


class CreateProjectFlow:
    """一个 `/metabot create` 的完整用例。"""

    def __init__(
        self,
        *,
        provisioner: Provisioner,
        delivery: ClaimDelivery,
        policy_getter: Callable[[], ProvisioningPolicy],
        matrix_http_getter: Callable[[], Any],
        logger: Any,
        translate: Callable[..., str],
    ):
        self._provisioner = provisioner
        self._delivery = delivery
        self._policy = policy_getter
        self._matrix_http = matrix_http_getter
        self.logger = logger
        self._t = translate

    async def create(
        self,
        request: CreateProjectRequest,
        target: ClaimTarget,
        *,
        actor: str = "",
    ) -> CreateProjectResult:
        # 先验证领取页地址，避免创建了项目/Token 后才发现无法交付。
        self._delivery.public_base_url()
        record, code = await self._provisioner.create(
            request.project,
            request.display_name,
            request.creator,
            actor or target.user_id,
            request.avatar,
            leave_auto_join_rooms=request.leave_auto_join_rooms,
        )
        warnings: list[str] = []
        try:
            await self._greet_creator(record)
        except Exception as exc:
            self.logger.warning(
                "发送 %s 的创建祝贺失败: %s", record.project, exc
            )
            warnings.append("greeting_failed")
        if record.last_error:
            warnings.append("profile_pending")
        await self._delivery.deliver(target, record, code)
        return CreateProjectResult(
            record=record,
            code=code,
            warnings=tuple(warnings),
        )

    async def _greet_creator(self, record: ProjectRecord) -> None:
        policy = self._policy()
        backend = await self._provisioner.backend_for(record)
        async with temporary_credentials(
            backend,
            record,
            logger=self.logger,
        ) as temp:
            http = self._matrix_http()
            await self._leave_auto_join_rooms(record, policy, http, temp.access_token)
            text = self._t(
                "created_welcome",
                project=record.project,
                user_id=record.user_id,
            )
            room = DirectRoom(
                TokenRoomGateway(http, temp.access_token),
                self.logger,
            )
            await room.create_and_send(
                record.creator,
                text,
                name=record.display_name or record.project,
                topic="MatrixMetaBot project bot",
            )

    async def _leave_auto_join_rooms(
        self,
        record: ProjectRecord,
        policy: ProvisioningPolicy,
        http: Any,
        token: str,
    ) -> None:
        if record.keep_auto_join_rooms:
            return
        if not policy.auto_join_rooms:
            self.logger.warning(
                f"{record.project} 请求退出自动加入房间，但 auto_join_rooms 未配置"
            )
            return
        try:
            left, failed = await http.leave_configured_rooms(
                token,
                policy.auto_join_rooms,
            )
        except Exception as exc:
            self.logger.warning(
                f"退出 {record.project} 的自动加入房间失败: {exc}"
            )
            return
        if left:
            self.logger.info(
                f"{record.project} 已退出 {len(left)} 个自动加入房间"
            )
        for room, error in failed:
            self.logger.warning(
                f"{record.project} 退出自动加入房间 {room} 失败: {error}"
            )
