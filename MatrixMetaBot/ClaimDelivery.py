"""把一次性领取链接投递给项目所有者。"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Optional, Protocol
from urllib.parse import quote, urlparse

from .DirectRoom import AdapterRoomGateway, DirectRoom
from .ProvisioningPolicy import ProvisioningPolicy
from .models import ProjectRecord, ProvisionError


@dataclass(frozen=True)
class ClaimTarget:
    """ClaimDelivery 需要的会话信息，隔离 ErisPulse Event。"""

    user_id: str
    is_private: bool
    account_id: str
    reply: Callable[[str], Awaitable[Any]]

    @classmethod
    def from_event(
        cls,
        event: Any,
        *,
        is_private: bool,
        account_id: str,
    ) -> "ClaimTarget":
        async def reply(text: str) -> Any:
            return await event.reply(text, method="Notice")

        return cls(
            user_id=str(event.get_user_id() or ""),
            is_private=is_private,
            account_id=account_id,
            reply=reply,
        )


class DeliveryStore(Protocol):
    """ClaimDelivery 只需要的投递状态接口。"""

    async def get_room(self, creator: str) -> dict[str, Any]: ...

    async def save_room(self, creator: str, room: dict[str, Any]) -> None: ...

    async def delete_room(self, creator: str) -> None: ...

    async def append_audit(self, entry: dict[str, Any]) -> None: ...


class ClaimDelivery:
    """领取链接的构造、私聊/控制房间回退与投递审计。"""

    def __init__(
        self,
        *,
        policy_getter: Callable[[], ProvisioningPolicy],
        matrix_context_getter: Callable[[], tuple[Any, str, str]],
        store_getter: Callable[[], Optional[DeliveryStore]],
        router_base_url_getter: Callable[[], str],
        logger: Any,
        translate: Callable[..., str],
        namespace: str,
    ):
        self._policy_getter = policy_getter
        self._matrix_context = matrix_context_getter
        self._store_getter = store_getter
        self._router_base_url_getter = router_base_url_getter
        self.logger = logger
        self._t = translate
        self.namespace = namespace

    def public_base_url(self) -> str:
        policy = self._policy_getter()
        raw = policy.public_base_url
        if not raw:
            try:
                raw = str(self._router_base_url_getter() or "").strip()
            except Exception:
                raw = ""
        if not raw:
            raise ProvisionError(
                "public_base_url is not configured",
                code="public_url_missing",
            )
        parsed = urlparse(raw)
        allow_http = policy.allow_insecure_http
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https":
            if not (
                allow_http
                and parsed.scheme == "http"
                and host in ("localhost", "127.0.0.1", "::1")
            ):
                raise ProvisionError(
                    "public_base_url must be https",
                    code="public_url_insecure",
                )
        return raw.rstrip("/")

    def link_for(self, code: str) -> str:
        return f"{self.public_base_url()}/{self.namespace}/claim#code={quote(code, safe='')}"

    def message_for(self, record: ProjectRecord, code: str) -> str:
        ttl = self._policy_getter().claim_ttl_minutes
        return self._t(
            "claim_message",
            project=record.project,
            user_id=record.user_id,
            backend=record.backend,
            ttl=ttl,
            link=self.link_for(code),
        )

    async def deliver(
        self,
        target: ClaimTarget,
        record: ProjectRecord,
        code: str,
    ) -> None:
        text = self.message_for(record, code)
        actor = target.user_id
        delivered_in_room = False
        if target.is_private and actor == record.creator:
            try:
                result = await target.reply(text)
                if not isinstance(result, dict) or result.get("status") != "ok":
                    raise ProvisionError("in-room claim delivery failed")
                delivered_in_room = True
            except Exception as exc:
                # 当前房间发送失败时回退到控制房间/私聊。
                self.logger.warning("私聊领取链接发送失败，尝试回退: %s", exc)
        if delivered_in_room:
            await self._audit(record, actor)
            return
        await self._send_private(
            record.creator,
            text,
            target.account_id,
            record.project,
        )
        await self._audit(record, actor)

    async def _send_private(
        self,
        creator: str,
        text: str,
        account: str,
        project: str = "",
    ) -> None:
        adapter, _, _ = self._matrix_context()
        direct = DirectRoom(AdapterRoomGateway(adapter, account), self.logger)
        store = self._store_getter()

        if store is not None:
            room = await store.get_room(creator)
            room_id = str(room.get("room_id") or "")
            if room_id:
                if await direct.send_room(room_id, text):
                    return
                await store.delete_room(creator)

        if await direct.send_user(creator, text):
            return

        try:
            room_id = await direct.create(
                creator,
                name="MatrixMetaBot",
                topic="Matrix bot token handoff",
            )
        except Exception as exc:
            raise ProvisionError(
                f"cannot create control room: {exc}",
                code="delivery_failed",
                params={"project": project},
            ) from exc
        if store is not None:
            await store.save_room(creator, {"room_id": room_id})
        if not await direct.send_room(room_id, text):
            if store is not None:
                await store.delete_room(creator)
            raise ProvisionError(
                "cannot send claim link to control room",
                code="delivery_failed",
                params={"project": project},
            )

    async def _audit(self, record: ProjectRecord, actor: str) -> None:
        store = self._store_getter()
        if store is None:
            return
        await store.append_audit(
            {
                "ts": time.time(),
                "action": "deliver_claim",
                "project": record.project,
                "actor": actor,
                "result": "ok",
                "detail": record.creator,
            }
        )
