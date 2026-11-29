"""命令层安全边界。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional, Protocol
from urllib.parse import quote


def member_ids_from_chunk(
    chunk: Any,
    *,
    memberships: Iterable[str] = ("join", "invite"),
) -> set[str]:
    """从 Matrix ``/rooms/{roomId}/members`` 的 chunk 提取指定状态的成员。

    默认统计 join/invite，忽略 leave、ban、knock。敏感命令应使用
    :func:`room_members_from_chunk` 区分 joined 与 pending，只承认已经真正
    加入的成员，并拒绝有待加入第三方的房间。
    """
    if not isinstance(chunk, list):
        return set()
    allowed = set(memberships)
    members: set[str] = set()
    for item in chunk:
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if not isinstance(content, dict):
            continue
        if content.get("membership") not in allowed:
            continue
        state_key = item.get("state_key")
        if isinstance(state_key, str) and state_key:
            members.add(state_key)
    return members


def joined_member_ids_from_chunk(chunk: Any) -> set[str]:
    """只提取 membership=join 的成员。"""
    return member_ids_from_chunk(chunk, memberships=("join",))


@dataclass(frozen=True)
class RoomMembers:
    """房间成员的两种状态：已加入，以及已受邀/敲门、可能加入的成员。"""

    joined: frozenset[str]
    pending: frozenset[str]

    @property
    def present(self) -> frozenset[str]:
        return self.joined | self.pending


def room_members_from_chunk(chunk: Any) -> RoomMembers:
    """从 Matrix 成员 chunk 同时提取 joined 和 pending（invite/knock）成员。"""
    if not isinstance(chunk, list):
        return RoomMembers(frozenset(), frozenset())
    joined: set[str] = set()
    pending: set[str] = set()
    for item in chunk:
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if not isinstance(content, dict):
            continue
        membership = content.get("membership")
        state_key = item.get("state_key")
        if not isinstance(state_key, str) or not state_key:
            continue
        if membership == "join":
            joined.add(state_key)
        elif membership in ("invite", "knock"):
            pending.add(state_key)
    return RoomMembers(frozenset(joined), frozenset(pending))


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


def is_accepted_private_chat(
    room: RoomMembers,
    *,
    sender: str,
    bot: str,
) -> bool:
    """双方都已加入，且没有第三方已加入或待加入时，才是已接受的私聊。"""
    if not isinstance(room, RoomMembers):
        return False
    return (
        is_private_membership(room.present, sender=sender, bot=bot)
        and {sender, bot}.issubset(room.joined)
    )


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

    async def members(self, room_id: str) -> RoomMembers: ...


class MatrixMembershipSource:
    """通过 MatrixAdapter 的账户 Token 读取房间成员与创建者。"""

    def __init__(self, matrix_context_getter: Callable[[], tuple[Any, str, str]]):
        self._matrix_context = matrix_context_getter

    async def _get(self, room_id: str, endpoint: str) -> Any:
        adapter, account_name, _ = self._matrix_context()
        result = await adapter.call_api(
            f"/_matrix/client/v3/rooms/{quote(room_id, safe='')}/{endpoint}",
            method="GET",
            account_id=account_name,
        )
        if not isinstance(result, dict) or result.get("status") != "ok":
            message = result.get("message") if isinstance(result, dict) else ""
            raise RuntimeError(message or f"{endpoint} request failed")
        return result.get("data")

    async def members(self, room_id: str) -> RoomMembers:
        data = await self._get(room_id, "members")
        if not isinstance(data, dict):
            return RoomMembers(frozenset(), frozenset())
        return room_members_from_chunk(data.get("chunk"))

    async def creator(self, room_id: str) -> str:
        """返回房间 ``m.room.create`` 事件的发送者。"""
        data = await self._get(room_id, "state/m.room.create")
        if not isinstance(data, dict):
            return ""
        return str(data.get("sender") or "")


class PrivateChatGuard:
    """敏感命令的私聊判断与创建邀请授权；无法确认时失败关闭。"""

    def __init__(self, source: MembershipSource, logger: Any):
        self._source = source
        self.logger = logger

    async def _context(self, event: Any) -> Optional[ChatContext]:
        try:
            context = ChatContext.from_event(event)
        except Exception:
            return None
        if context is None:
            return None
        try:
            room = await self._source.members(context.room_id)
        except Exception as exc:
            try:
                self.logger.warning("无法校验私聊房间成员: %s", exc)
            except Exception:
                pass
            return None
        if not is_accepted_private_chat(
            room,
            sender=context.sender,
            bot=context.bot,
        ):
            return None
        return context

    async def is_private(self, event: Any) -> bool:
        return await self._context(event) is not None

    async def is_invite_granted(self, event: Any) -> bool:
        """发送者是否通过“创建私聊并邀请元机器人”获得创建授权。

        需要同时满足：房间是双方都已 join 的二人私聊，且房间创建者是发送者。
        元机器人主动创建并邀请用户的私聊（如领取链接控制房间）不授予创建权限。
        """
        context = await self._context(event)
        if context is None:
            return False
        creator = getattr(self._source, "creator", None)
        if creator is None:
            return False
        try:
            room_creator = await creator(context.room_id)
        except Exception as exc:
            try:
                self.logger.warning("无法校验私聊房间创建者: %s", exc)
            except Exception:
                pass
            return False
        return bool(room_creator) and room_creator == context.sender
