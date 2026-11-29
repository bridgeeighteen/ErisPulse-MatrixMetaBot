"""私聊房间的创建、邀请和发送策略。"""

from __future__ import annotations

from typing import Any, Protocol

from .models import ProvisionError


def direct_room_body(
    user_id: str,
    name: str,
    topic: str,
    *,
    history_visibility: str = "invited",
) -> dict[str, Any]:
    """两种房间创建路径共用的 Matrix createRoom body。"""
    return {
        "preset": "trusted_private_chat",
        "is_direct": True,
        "invite": [user_id],
        "name": name[:255],
        "topic": topic[:255],
        "initial_state": [
            {
                "type": "m.room.history_visibility",
                "state_key": "",
                "content": {"history_visibility": history_visibility},
            }
        ],
    }


class RoomGateway(Protocol):
    async def create_room(self, body: dict[str, Any]) -> str: ...

    async def send_room(self, room_id: str, text: str) -> bool: ...

    async def send_user(self, user_id: str, text: str) -> bool: ...


class AdapterRoomGateway:
    """通过 MatrixAdapter 的管理员账户创建/发送房间消息。"""

    def __init__(self, adapter: Any, account: str):
        self.adapter = adapter
        self.account = account

    async def create_room(self, body: dict[str, Any]) -> str:
        result = await self.adapter.call_api(
            "/_matrix/client/v3/createRoom",
            method="POST",
            account_id=self.account or None,
            **body,
        )
        if not isinstance(result, dict) or result.get("status") != "ok":
            message = result.get("message") if isinstance(result, dict) else ""
            raise ProvisionError(
                f"createRoom failed: {message or 'adapter returned no status'}",
                code="delivery_failed",
            )
        data = result.get("data")
        room_id = str((data or {}).get("room_id") or "")
        if not room_id.startswith("!"):
            raise ProvisionError(
                "createRoom did not return a room ID",
                code="delivery_failed",
            )
        return room_id

    async def send_room(self, room_id: str, text: str) -> bool:
        try:
            send = self.adapter.Send.To("group", room_id)
            if self.account:
                send = send.Using(self.account)
            result = await send.Notice(text)
            return isinstance(result, dict) and result.get("status") == "ok"
        except Exception:
            return False

    async def send_user(self, user_id: str, text: str) -> bool:
        try:
            send = self.adapter.Send.To("user", user_id)
            if self.account:
                send = send.Using(self.account)
            result = await send.Notice(text)
            return isinstance(result, dict) and result.get("status") == "ok"
        except Exception:
            return False


class TokenRoomGateway:
    """通过指定 Bot Token 创建/发送房间消息。"""

    def __init__(self, http: Any, token: str):
        self.http = http
        self.token = token

    async def create_room(self, body: dict[str, Any]) -> str:
        return await self.http.create_room_from_body(self.token, body)

    async def send_room(self, room_id: str, text: str) -> bool:
        try:
            await self.http.send_message(self.token, room_id, text)
            return True
        except Exception:
            return False

    async def send_user(self, user_id: str, text: str) -> bool:
        # 新 Bot 还没有已知的 DM 房间；由 DirectRoom.create_and_send 建房间。
        return False


class DirectRoom:
    """统一的私聊房间策略：建房间、邀请、发送。"""

    def __init__(self, gateway: RoomGateway, logger: Any = None):
        self._gateway = gateway
        self.logger = logger

    async def create(
        self,
        user_id: str,
        *,
        name: str = "MatrixMetaBot",
        topic: str = "",
        history_visibility: str = "invited",
    ) -> str:
        return await self._gateway.create_room(
            direct_room_body(
                user_id,
                name,
                topic,
                history_visibility=history_visibility,
            )
        )

    async def send_room(self, room_id: str, text: str) -> bool:
        return await self._gateway.send_room(room_id, text)

    async def send_user(self, user_id: str, text: str) -> bool:
        return await self._gateway.send_user(user_id, text)

    async def create_and_send(
        self,
        user_id: str,
        text: str,
        *,
        name: str = "MatrixMetaBot",
        topic: str = "",
        history_visibility: str = "invited",
    ) -> str:
        room_id = await self.create(
            user_id,
            name=name,
            topic=topic,
            history_visibility=history_visibility,
        )
        if not await self.send_room(room_id, text):
            raise ProvisionError(
                "cannot send message to direct room",
                code="delivery_failed",
            )
        return room_id
