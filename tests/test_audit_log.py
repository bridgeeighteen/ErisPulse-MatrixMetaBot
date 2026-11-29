"""AuditLog append/read/trim and concurrent append tests."""

from __future__ import annotations

import asyncio
import copy
import unittest

from MatrixMetaBot.AuditLog import AuditLog


class FakeStorage:
    def __init__(self):
        self.data: dict[str, object] = {}

    async def aget(self, key):
        return copy.deepcopy(self.data.get(key))

    async def aset(self, key, value):
        self.data[key] = copy.deepcopy(value)

    async def adelete(self, key):
        self.data.pop(key, None)

    async def aget_all_keys(self):
        return list(self.data)


class AuditLogTests(unittest.IsolatedAsyncioTestCase):
    async def test_append_and_read_limit(self):
        log = AuditLog(FakeStorage())
        for ts in (1, 2, 3):
            await log.append({"ts": ts, "action": f"a{ts}"})

        entries = await log.entries(2)
        self.assertEqual([item["ts"] for item in entries], [2, 3])

    async def test_concurrent_appends_do_not_overwrite(self):
        log = AuditLog(FakeStorage())
        await asyncio.gather(
            *(log.append({"ts": index, "action": f"a{index}"}) for index in range(50))
        )

        entries = await log.entries(100)
        self.assertEqual(len(entries), 50)
        self.assertEqual({item["action"] for item in entries}, {f"a{i}" for i in range(50)})

    async def test_trim_keeps_newest_entries(self):
        ticks = iter(range(1, 100))
        log = AuditLog(
            FakeStorage(),
            max_entries=3,
            clock=lambda: next(ticks),
        )
        for ts in (1, 2, 3, 4, 5):
            await log.append({"ts": ts, "action": f"a{ts}"})

        entries = await log.entries(10)
        self.assertEqual([item["ts"] for item in entries], [3, 4, 5])

    async def test_non_dict_entry_is_rejected(self):
        log = AuditLog(FakeStorage())
        with self.assertRaises(TypeError):
            await log.append("not-a-dict")  # type: ignore[arg-type]

    async def test_invalid_limit_falls_back(self):
        log = AuditLog(FakeStorage())
        await log.append({"ts": 1, "action": "a"})
        entries = await log.entries("not-a-number")  # type: ignore[arg-type]
        self.assertEqual(len(entries), 1)


if __name__ == "__main__":
    unittest.main()
