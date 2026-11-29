"""审计日志的独立存储 seam：追加写，不做读-改-写。"""

from __future__ import annotations

import secrets
import time
from typing import Any, Callable

AUDIT_PREFIX = "MatrixMetaBot:audit:"
MAX_AUDIT_ENTRIES = 200


class AuditLog:
    """每条审计记录一个 key，避免并发 append 互相覆盖。"""

    def __init__(
        self,
        storage: Any,
        *,
        max_entries: int = MAX_AUDIT_ENTRIES,
        clock: Callable[[], int] = time.time_ns,
    ):
        self.storage = storage
        self.max_entries = max(1, int(max_entries))
        self._clock = clock

    async def append(self, entry: dict[str, Any]) -> None:
        if not isinstance(entry, dict):
            raise TypeError("audit entry must be a dict")
        # 追加写：每个 entry 一个唯一 key。时钟只用于排序/裁剪，不参与覆盖。
        key = f"{AUDIT_PREFIX}{int(self._clock()):020d}:{secrets.token_hex(4)}"
        await self.storage.aset(key, entry)
        await self._trim()

    async def entries(self, limit: int = 20) -> list[dict[str, Any]]:
        try:
            limit = max(1, int(limit))
        except (TypeError, ValueError):
            limit = 20
        keys = await self.storage.aget_all_keys()
        recent_keys = sorted(
            str(key)
            for key in (keys or [])
            if str(key).startswith(AUDIT_PREFIX)
        )[-limit:]
        result: list[dict[str, Any]] = []
        for key in recent_keys:
            raw = await self.storage.aget(key)
            if isinstance(raw, dict):
                result.append(raw)
        return result

    async def _trim(self) -> None:
        keys = await self.storage.aget_all_keys()
        audit_keys = sorted(
            str(key)
            for key in (keys or [])
            if str(key).startswith(AUDIT_PREFIX)
        )
        excess = len(audit_keys) - self.max_entries
        for key in audit_keys[: max(0, excess)]:
            await self.storage.adelete(key)
