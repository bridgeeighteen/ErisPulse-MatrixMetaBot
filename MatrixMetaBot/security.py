"""命令层安全边界。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional, Protocol
from urllib.parse import quote


def member_ids_from_chunk(chunk: Any) -> set[str]:
    """从 Matrix ``/rooms/{roomId}/members`` 的 chunk 提取当前成员。

    只统计 join/invite；leave、ban、knock 不应让房间继续被视为私聊。
    """
    if not isinstance(chunk, list):
        return set()
    members: set[str] = set()
    for item in chunk:
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if not isinstance(content, dict):
            continue
        if content.get("membership") not in ("join", "invite"):
            continue
        state_key = item.get("state_key")
        if isinstance(state_key, str) and state_key:
            members.add(state_key)
    return members


def is_private_membership(
    members: Iterable[str],
    *,
    sender: str,
    bot: str,
) -> bool:
    """房间当前成员恰好是发送者与元机器人时，才视为私聊。"""
    if not sender or not bot or sender == bot:
        return False
    return set(members) == {sender, bot}


@dataclass(frozen=True)
class ChatContext:
    """一次 Matrix 事件中与私聊判断相关的值。"""

    room_id: str
    sender: str
    bot: str

    @classmethod
    def from_event(cls, event: Any) -> Optional["ChatContext"]:
        room_id = str(event.get("matrix_room_id") or "")
        sender = str(event.get_user_id() or "")
        bot = str(event.get_self_user_id() or "")
        if not room_id or not sender or not bot:
            return None
        return cls(room_id=room_id, sender=sender, bot=bot)


class MembershipSource(Protocol):
    """私聊判断需要的最小房间成员接口。"""

    async def members(self, room_id: str) -> set[str]: ...


class MatrixMembershipSource:
    """通过 MatrixAdapter 的账户 Token 读取房间成员。"""

    def __init__(self, matrix_context_getter: Callable[[], tuple[Any, str, str]]):
        self._matrix_context = matrix_context_getter

    async def members(self, room_id: str) -> set[str]:
        adapter, account_name, _ = self._matrix_context()
        result = await adapter.call_api(
            f"/_matrix/client/v3/rooms/{quote(room_id, safe='')}/members",
            method="GET",
            account_id=account_name,
        )
        if not isinstance(result, dict) or result.get("status") != "ok":
            message = result.get("message") if isinstance(result, dict) else ""
            raise RuntimeError(message or "room members request failed")
        data = result.get("data")
        if not isinstance(data, dict):
            return set()
        return member_ids_from_chunk(data.get("chunk"))


class PrivateChatGuard:
    """敏感命令的私聊判断；无法确认时失败关闭。"""

    def __init__(self, source: MembershipSource, logger: Any):
        self._source = source
        self.logger = logger

    async def is_private(self, event: Any) -> bool:
        try:
            context = ChatContext.from_event(event)
        except Exception:
            return False
        if context is None:
            return False
        try:
            members = await self._source.members(context.room_id)
        except Exception as exc:
            try:
                self.logger.warning("无法校验私聊房间成员: %s", exc)
            except Exception:
                pass
            return False
        return is_private_membership(
            members,
            sender=context.sender,
            bot=context.bot,
        )
