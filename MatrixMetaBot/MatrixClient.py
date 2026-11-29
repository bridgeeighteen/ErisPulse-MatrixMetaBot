"""Matrix Client-Server API 封装（项目 Bot Token 与资料管理）。"""

from __future__ import annotations

import asyncio
import ipaddress
import mimetypes
import socket
import uuid
from typing import Any, Optional
from urllib.parse import quote, urljoin, urlparse

from .DirectRoom import DirectRoom, TokenRoomGateway, direct_room_body
from .models import MatrixHTTPError

_IMAGE_MAGIC = (
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF87a",
    b"GIF89a",
)


def _looks_like_image(data: bytes, content_type: str = "") -> bool:
    if any(data.startswith(prefix) for prefix in _IMAGE_MAGIC):
        return True
    if len(data) > 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return True
    if len(data) > 12 and data[4:8] == b"ftyp" and content_type in (
        "image/avif",
        "image/heic",
        "image/heif",
    ):
        return True
    return False


def _is_mxc(value: str) -> bool:
    if not value.startswith("mxc://"):
        return False
    rest = value[6:]
    server, sep, media_id = rest.partition("/")
    if not sep or not server or not media_id:
        return False
    return not any(char.isspace() or ord(char) < 0x20 for char in value)


class MatrixHTTP:
    """只依赖 ``sdk.client`` 的轻量 Matrix HTTP 客户端。"""

    def __init__(self, sdk: Any, homeserver: str):
        self.sdk = sdk
        self.homeserver = (homeserver or "").rstrip("/")

    def _url(self, path: str) -> str:
        if not self.homeserver:
            raise MatrixHTTPError("homeserver is not configured")
        return f"{self.homeserver}{path}"

    @staticmethod
    def _headers(token: Optional[str] = None, *, json_body: bool = False) -> dict[str, str]:
        headers: dict[str, str] = {"Accept": "application/json"}
        if json_body:
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def _client(self) -> Any:
        client = getattr(self.sdk, "client", None)
        if client is None:
            raise MatrixHTTPError("ErisPulse client is unavailable")
        return client

    async def _json_request(
        self,
        method: str,
        path: str,
        *,
        token: Optional[str] = None,
        body: Optional[dict[str, Any]] = None,
        timeout: float = 30.0,
        max_retries: int = 1,
    ) -> dict[str, Any]:
        client = self._client()
        url = self._url(path)
        headers = self._headers(token, json_body=body is not None)
        kwargs: dict[str, Any] = {"headers": headers, "timeout": timeout, "max_retries": max_retries}
        upper = method.upper()
        if upper == "GET":
            resp = await client.get(url, **kwargs)
        elif upper == "PUT":
            resp = await client.put(url, json=body or {}, **kwargs)
        elif upper == "DELETE":
            resp = await client.delete(url, **kwargs)
        else:
            resp = await client.post(url, json=body or {}, **kwargs)

        payload: Any = {}
        try:
            payload = await resp.json()
        except Exception:
            try:
                payload = {"error": await resp.text()}
            except Exception:
                payload = {}

        if resp.status < 200 or resp.status >= 300:
            if isinstance(payload, dict):
                errcode = str(payload.get("errcode") or "")
                message = str(payload.get("error") or payload.get("message") or "")
            else:
                errcode = ""
                message = str(payload)
            raise MatrixHTTPError(
                f"Matrix API {method} {path} failed: HTTP {resp.status} {errcode} {message}".strip(),
                status=resp.status,
                errcode=errcode,
            )
        return payload if isinstance(payload, dict) else {"data": payload}

    async def _raw_request(
        self,
        method: str,
        path: str,
        *,
        token: str,
        data: bytes,
        content_type: str,
        timeout: float = 120.0,
    ) -> dict[str, Any]:
        client = self._client()
        url = self._url(path)
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": content_type,
            "Accept": "application/json",
        }
        if method.upper() == "POST":
            resp = await client.post(
                url,
                data=data,
                headers=headers,
                timeout=timeout,
                max_retries=0,
            )
        else:
            resp = await client.put(
                url,
                data=data,
                headers=headers,
                timeout=timeout,
                max_retries=0,
            )
        try:
            payload = await resp.json()
        except Exception:
            payload = {}
        if resp.status < 200 or resp.status >= 300:
            message = ""
            if isinstance(payload, dict):
                message = str(payload.get("error") or payload.get("errcode") or "")
            raise MatrixHTTPError(
                f"Matrix media upload failed: HTTP {resp.status} {message}".strip(),
                status=resp.status,
                errcode=str(payload.get("errcode") or "") if isinstance(payload, dict) else "",
            )
        return payload if isinstance(payload, dict) else {}

    async def whoami(self, token: str) -> dict[str, Any]:
        return await self._json_request(
            "GET", "/_matrix/client/v3/account/whoami", token=token
        )

    async def login(
        self,
        user_id: str,
        password: str,
        device_id: str,
        display_name: str = "",
    ) -> dict[str, Any]:
        return await self._json_request(
            "POST",
            "/_matrix/client/v3/login",
            body={
                "type": "m.login.password",
                "identifier": {"type": "m.id.user", "user": user_id},
                "password": password,
                "device_id": device_id,
                "initial_device_display_name": display_name or "MatrixMetaBot project bot",
                "refresh_token": False,
            },
            timeout=30.0,
            # 登录不要自动重试：响应丢失时重试可能产生额外 Token。
            max_retries=0,
        )

    async def logout(self, token: str, *, strict: bool = False) -> None:
        try:
            await self._json_request(
                "POST", "/_matrix/client/v3/logout", token=token, body={}, timeout=15.0
            )
        except Exception:
            # 临时 Token 即使注销失败也会在短时间内过期。
            if strict:
                raise

    async def set_displayname(self, token: str, user_id: str, display_name: str) -> None:
        await self._json_request(
            "PUT",
            f"/_matrix/client/v3/profile/{quote(user_id, safe='')}/displayname",
            token=token,
            body={"displayname": display_name},
        )

    async def set_avatar(self, token: str, user_id: str, mxc_uri: str) -> None:
        await self._json_request(
            "PUT",
            f"/_matrix/client/v3/profile/{quote(user_id, safe='')}/avatar_url",
            token=token,
            body={"avatar_url": mxc_uri},
        )

    async def upload_media(
        self,
        token: str,
        data: bytes,
        content_type: str,
        filename: str = "",
    ) -> str:
        if not filename:
            ext = mimetypes.guess_extension(content_type.split(";", 1)[0]) or ".bin"
            filename = f"avatar{ext}"
        payload = await self._raw_request(
            "POST",
            f"/_matrix/media/v3/upload?filename={quote(filename, safe='')}",
            token=token,
            data=data,
            content_type=content_type,
        )
        content_uri = str(payload.get("content_uri") or "")
        if not _is_mxc(content_uri):
            raise MatrixHTTPError("media upload did not return a valid MXC URI")
        return content_uri

    async def create_room(
        self,
        token: str,
        *,
        invite: list[str],
        name: str,
        topic: str = "",
        encrypted: bool = False,
        history_visibility: str = "invited",
    ) -> str:
        """创建控制房间；默认让被邀请者加入后能看到邀请后发送的消息。"""
        if not invite:
            raise MatrixHTTPError("createRoom requires at least one invitee")
        body = direct_room_body(
            invite[0],
            name,
            topic,
            history_visibility=history_visibility,
        )
        if len(invite) > 1:
            body["invite"] = list(invite)
        if encrypted:
            body["initial_state"].append(
                {
                    "type": "m.room.encryption",
                    "state_key": "",
                    "content": {"algorithm": "m.megolm.v1.aes-sha2"},
                }
            )
        return await self.create_room_from_body(token, body)

    async def create_room_from_body(
        self,
        token: str,
        body: dict[str, Any],
    ) -> str:
        """用完整 createRoom body 创建房间，供 DirectRoom 复用。"""
        payload = await self._json_request(
            "POST",
            "/_matrix/client/v3/createRoom",
            token=token,
            body=body,
            # createRoom 不是幂等接口，超时重试可能创建多个房间。
            max_retries=0,
        )
        room_id = str(payload.get("room_id") or "")
        if not room_id.startswith("!"):
            raise MatrixHTTPError("createRoom did not return a valid room ID")
        return room_id

    async def send_message(
        self,
        token: str,
        room_id: str,
        text: str,
        *,
        msgtype: str = "m.notice",
    ) -> str:
        """以指定 Token 的身份向房间发送一条消息，返回 event_id。"""
        txn_id = uuid.uuid4().hex
        payload = await self._json_request(
            "PUT",
            f"/_matrix/client/v3/rooms/{quote(room_id, safe='')}"
            f"/send/m.room.message/{txn_id}",
            token=token,
            body={"msgtype": msgtype, "body": text},
        )
        return str(payload.get("event_id") or "")

    async def send_direct_message(
        self,
        token: str,
        user_id: str,
        text: str,
        *,
        name: str = "",
        topic: str = "",
        history_visibility: str = "invited",
    ) -> str:
        """以指定 Token 创建私聊、邀请用户并发送消息，返回房间 ID。"""
        room = DirectRoom(TokenRoomGateway(self, token))
        return await room.create_and_send(
            user_id,
            text,
            name=name or "MatrixMetaBot",
            topic=topic,
            history_visibility=history_visibility,
        )

    async def joined_rooms(self, token: str) -> list[str]:
        """返回 Token 所属用户当前加入的房间 ID。"""
        payload = await self._json_request(
            "GET", "/_matrix/client/v3/joined_rooms", token=token
        )
        joined = payload.get("joined_rooms")
        if not isinstance(joined, list):
            return []
        return [
            str(room_id)
            for room_id in joined
            if isinstance(room_id, str) and room_id.startswith("!")
        ]

    async def resolve_room_alias(self, token: str, alias: str) -> str:
        """把 Matrix 房间别名解析为房间 ID。"""
        payload = await self._json_request(
            "GET",
            f"/_matrix/client/v3/directory/room/{quote(alias, safe='')}",
            token=token,
        )
        room_id = str(payload.get("room_id") or "")
        if not room_id.startswith("!"):
            raise MatrixHTTPError("room alias did not resolve to a room ID")
        return room_id

    async def leave_room(self, token: str, room_id: str) -> None:
        """以指定 Token 的身份退出房间。"""
        await self._json_request(
            "POST",
            f"/_matrix/client/v3/rooms/{quote(room_id, safe='')}/leave",
            token=token,
            body={},
            # leave 可重入；重试时若已退出，调用方会把 404 视为完成。
            max_retries=1,
        )

    async def leave_configured_rooms(
        self,
        token: str,
        rooms: list[str] | tuple[str, ...],
    ) -> tuple[list[str], list[tuple[str, str]]]:
        """退出配置中的自动加入房间。

        只处理用户当前已加入的房间；支持房间 ID 和 `#alias:server`。
        返回 ``(left_room_ids, failures)``。
        """
        entries = [str(room or "").strip() for room in rooms]
        entries = [entry for entry in entries if entry]
        if not entries:
            return [], []
        joined = set(await self.joined_rooms(token))
        left: list[str] = []
        failed: list[tuple[str, str]] = []
        for entry in entries:
            try:
                if entry.startswith("#"):
                    room_id = await self.resolve_room_alias(token, entry)
                elif entry.startswith("!"):
                    room_id = entry
                else:
                    raise MatrixHTTPError(
                        "auto-join room must be a room ID or alias"
                    )
            except Exception as exc:
                failed.append((entry, str(exc)))
                continue
            if room_id not in joined:
                continue
            try:
                await self.leave_room(token, room_id)
            except MatrixHTTPError as exc:
                if exc.status == 404:
                    # 已经不在房间内，视为完成。
                    joined.discard(room_id)
                    continue
                failed.append((entry, str(exc)))
            except Exception as exc:
                failed.append((entry, str(exc)))
            else:
                left.append(room_id)
                joined.discard(room_id)
        return left, failed

    async def fetch_remote_image(self, url: str, max_bytes: int) -> tuple[bytes, str]:
        current_url = str(url or "")
        await validate_public_https_url(current_url)
        client = self._client()
        for _ in range(5):
            resp = await client.get(
                current_url,
                timeout=30.0,
                max_retries=0,
                # 由本方法逐跳校验 Location，避免客户端直接跟随到内网地址。
                allow_redirects=False,
            )
            if resp.status not in (301, 302, 303, 307, 308):
                break
            location = str((resp.headers or {}).get("Location", "") or "")
            if not location:
                raise MatrixHTTPError(
                    "avatar redirect has no Location",
                    status=resp.status,
                )
            current_url = urljoin(current_url, location)
            try:
                await validate_public_https_url(current_url)
            except Exception as exc:
                raise MatrixHTTPError(f"avatar redirect rejected: {exc}") from exc
        else:
            raise MatrixHTTPError("avatar redirects too many times")
        if resp.status < 200 or resp.status >= 300:
            raise MatrixHTTPError(
                f"avatar download failed: HTTP {resp.status}",
                status=resp.status,
            )
        try:
            final_url = str(getattr(resp, "url", "") or current_url)
            await validate_public_https_url(final_url)
        except Exception as exc:
            raise MatrixHTTPError(f"avatar redirect rejected: {exc}") from exc
        headers = resp.headers or {}
        content_type = str(headers.get("Content-Type", "") or "").split(";", 1)[0].strip().lower()
        if content_type and not content_type.startswith("image/"):
            raise MatrixHTTPError(f"avatar content type is not an image: {content_type}")
        length_header = headers.get("Content-Length")
        if length_header:
            try:
                if int(length_header) > max_bytes:
                    raise MatrixHTTPError("avatar is too large")
            except ValueError:
                pass
        data = await resp.read()
        if len(data) > max_bytes:
            raise MatrixHTTPError("avatar is too large")
        if not data:
            raise MatrixHTTPError("avatar is empty")
        if not _looks_like_image(data, content_type):
            raise MatrixHTTPError("avatar does not look like a supported image")
        if not content_type:
            content_type = "image/png"
        return data, content_type

    async def apply_profile(
        self,
        token: str,
        user_id: str,
        display_name: Optional[str],
        avatar_source: str,
        max_avatar_bytes: int,
    ) -> str:
        """用 Bot 个人 Token 修改昵称/头像，返回最终 MXC 头像。"""
        if display_name is not None:
            await self.set_displayname(token, user_id, display_name)

        source = (avatar_source or "").strip()
        if not source:
            return ""
        if _is_mxc(source):
            await self.set_avatar(token, user_id, source)
            return source
        if source.startswith("https://"):
            data, content_type = await self.fetch_remote_image(source, max_avatar_bytes)
            mxc = await self.upload_media(token, data, content_type)
            await self.set_avatar(token, user_id, mxc)
            return mxc
        raise MatrixHTTPError("avatar must be an mxc:// URI or an https:// URL")


async def validate_public_https_url(url: str) -> None:
    """阻止明显的 SSRF 目标（管理员提供的 URL 头像）。"""
    parsed = urlparse(url)
    if parsed.scheme != "https":
        raise ValueError("only https:// URLs are allowed")
    if parsed.username or parsed.password:
        raise ValueError("URL credentials are not allowed")
    if parsed.port not in (None, 443):
        raise ValueError("only the default HTTPS port is allowed")
    host = parsed.hostname
    if not host:
        raise ValueError("URL has no hostname")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(
            host, 443, type=socket.SOCK_STREAM
        )
    except socket.gaierror as exc:
        raise ValueError(f"cannot resolve avatar host: {host}") from exc
    if not infos:
        raise ValueError("avatar host did not resolve")
    for info in infos:
        raw_ip = info[4][0]
        try:
            ip = ipaddress.ip_address(raw_ip)
        except ValueError as exc:
            raise ValueError(f"invalid resolved address: {raw_ip}") from exc
        if not ip.is_global:
            raise ValueError(f"avatar host resolves to a non-public address: {raw_ip}")
