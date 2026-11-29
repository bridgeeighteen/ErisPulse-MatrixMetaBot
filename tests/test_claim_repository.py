"""ClaimRepository domain-operation tests."""

from __future__ import annotations

import copy
import unittest

from MatrixMetaBot.ClaimRepository import ClaimRepository
from MatrixMetaBot.models import (
    STATUS_ACTIVE,
    ClaimError,
    ClaimRecord,
    ProjectRecord,
)


class FakeContext:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeStorage:
    def __init__(self):
        self.data = {}

    async def aget(self, key):
        return copy.deepcopy(self.data.get(key))

    async def aset(self, key, value):
        self.data[key] = copy.deepcopy(value)

    async def adelete(self, key):
        self.data.pop(key, None)

    async def aget_all_keys(self):
        return list(self.data)

    def atransaction(self):
        return FakeContext()


class FakeLogger:
    def warning(self, *args, **kwargs):
        pass


def make_record():
    return ProjectRecord(
        project="weather",
        backend="synapse",
        server_name="example.org",
        user_id="@weather_bot:example.org",
        localpart="weather_bot",
        backend_user_ref="@weather_bot:example.org",
        creator="@alice:example.org",
        display_name="Weather",
        created_by="@admin:example.org",
        created_at=1.0,
        status=STATUS_ACTIVE,
    )


def make_claim(code_hash="old", *, expires=100.0):
    return ClaimRecord(
        code_hash=code_hash,
        project="weather",
        backend="synapse",
        creator="@alice:example.org",
        token_enc="enc",
        user_id="@weather_bot:example.org",
        device_id="META-0123456789",
        homeserver="https://matrix.example.org",
        token_ref="device",
        token_expires_at=None,
        created_at=1.0,
        expires_at=expires,
        issued_by="@admin:example.org",
    )


class ClaimRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_save_issued_claim_replaces_old_hash(self):
        storage = FakeStorage()
        repo = ClaimRepository(storage, FakeLogger())
        record = make_record()
        await repo.save_project(record)
        await repo.save_claim(make_claim("old"))
        record.claim_hash = "old"

        await repo.save_issued_claim(record, make_claim("new"))

        self.assertIsNone(await repo.get_claim("old"))
        self.assertIsNotNone(await repo.get_claim("new"))
        saved = await repo.get_project("weather")
        self.assertEqual(saved.claim_hash, "new")
        self.assertEqual(saved.status, STATUS_ACTIVE)

    async def test_consume_claim_is_one_domain_operation(self):
        storage = FakeStorage()
        repo = ClaimRepository(storage, FakeLogger())
        record = make_record()
        record.claim_hash = "code"
        await repo.save_project(record)
        await repo.save_claim(make_claim("code"))

        project, claim = await repo.consume_claim("code", 2.0)

        self.assertEqual(claim.code_hash, "code")
        self.assertEqual(project.claim_hash, "")
        self.assertIsNone(await repo.get_claim("code"))
        saved = await repo.get_project("weather")
        self.assertEqual(saved.last_claimed_at, 2.0)

    async def test_consume_rejects_expired_claim(self):
        storage = FakeStorage()
        repo = ClaimRepository(storage, FakeLogger())
        record = make_record()
        record.claim_hash = "code"
        await repo.save_project(record)
        await repo.save_claim(make_claim("code", expires=1.0))

        with self.assertRaises(ClaimError) as ctx:
            await repo.consume_claim("code", 2.0)
        self.assertEqual(ctx.exception.code, "claim_invalid")


if __name__ == "__main__":
    unittest.main()
