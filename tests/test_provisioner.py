"""Provisioner lifecycle tests with in-memory fakes."""

from __future__ import annotations

import asyncio
import copy
import unittest
from types import SimpleNamespace

from MatrixMetaBot.ClaimVault import TokenVault, hash_code
from MatrixMetaBot.config import MatrixMetaBotConfig
from MatrixMetaBot.CreateProjectFlow import CreateProjectFlow, CreateProjectRequest
from MatrixMetaBot.models import (
    BackendUser,
    ClaimError,
    IssuedToken,
    ProvisionError,
    STATUS_ACTIVE,
    STATUS_REVOKED,
    TempToken,
)
from MatrixMetaBot.ProvisioningPolicy import ProvisioningPolicy
from MatrixMetaBot.Provisioner import (
    Provisioner,
    localpart_for,
    normalize_project,
)


class NullContext:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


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

    def atransaction(self):
        return NullContext()


class FakeLogger:
    def __init__(self):
        self.records: list[str] = []

    def info(self, *args, **kwargs):
        self.records.append("info")

    def warning(self, *args, **kwargs):
        self.records.append("warning")

    def error(self, *args, **kwargs):
        self.records.append("error")


class FakeBackend:
    def __init__(self, name="synapse", server_name="example.org"):
        self.name = name
        self.server_name = server_name
        self.existing = None
        self.created = []
        self.issue_count = 0
        self.revoke_calls = []
        self.deactivate_calls = []
        self.temp_calls = 0
        self.revoked_temp_calls = 0

    async def prepare(self):
        return None

    async def find_user(self, localpart, user_id):
        return self.existing

    async def create_user(self, localpart, user_id):
        user = BackendUser(user_id=user_id, localpart=localpart, backend_ref="ref-1")
        self.created.append(user)
        return user

    async def issue_token(self, record):
        self.issue_count += 1
        return IssuedToken(
            access_token=f"tok-{self.issue_count}",
            token_ref=f"ref-{self.issue_count}",
            device_id=record.device_id,
            expires_at=None,
        )

    async def revoke_token(self, record):
        self.revoke_calls.append(record.project)

    async def mint_profile_token(self, record):
        self.temp_calls += 1
        return TempToken("temp-token", "temp-ref", "logout")

    async def revoke_profile_token(self, temp):
        self.revoked_temp_calls += 1

    async def deactivate_user(self, record):
        self.deactivate_calls.append(record.project)


class FakeHTTP:
    def __init__(self):
        self.homeserver = "https://matrix.example.org"
        self.profile_calls = []
        self.greetings = []
        self.leaves = []
        self.events = []
        self.fail_profile = False
        self.fail_greeting = False
        self.fail_leave = False
        self.room_bodies = []

    async def apply_profile(self, token, user_id, display_name, avatar_source, max_bytes):
        if self.fail_profile:
            raise RuntimeError("profile failed")
        self.profile_calls.append((token, user_id, display_name, avatar_source))
        if avatar_source.startswith("mxc://"):
            return avatar_source
        return ""

    async def create_room_from_body(self, token, body):
        self.room_bodies.append((token, body))
        return "!greeting:example.org"

    async def send_message(self, token, room_id, text):
        if self.fail_greeting:
            raise RuntimeError("greeting failed")
        self.events.append("greeting")
        self.greetings.append((token, room_id, text))

    async def leave_configured_rooms(self, token, rooms):
        if self.fail_leave:
            raise RuntimeError("leave failed")
        self.events.append("leave")
        self.leaves.append((token, tuple(rooms)))
        return list(rooms), []


def make_provisioner():
    storage = FakeStorage()
    backend = FakeBackend()
    http = FakeHTTP()
    logger = FakeLogger()
    cfg = MatrixMetaBotConfig()
    cfg.localpart_suffix = "_bot"
    cfg.claim_ttl_minutes = 15
    cfg.reserved_localparts = ["admin_bot"]
    cfg.allow_remote_owners = False
    now = [1000.0]
    vault = TokenVault("unit-test-secret")
    p = Provisioner(
        None,
        logger,
        lambda: ProvisioningPolicy.from_config(cfg),
        lambda: _backend_getter(backend),
        lambda: http,
        lambda: vault,
        storage=storage,
        clock=lambda: now[0],
    )
    return p, storage, backend, http, cfg, now


async def _backend_getter(backend):
    return backend


class FakeDelivery:
    def __init__(self):
        self.delivered = []

    def public_base_url(self):
        return "https://bot.example.org"

    async def deliver(self, target, record, code):
        self.delivered.append((target, record, code))


def make_create_flow(p, http, cfg, delivery):
    return CreateProjectFlow(
        provisioner=p,
        delivery=delivery,
        policy_getter=lambda: ProvisioningPolicy.from_config(cfg),
        matrix_http_getter=lambda: http,
        logger=p.logger,
        translate=lambda key, **kwargs: "Welcome!",
    )


class ProvisionerTests(unittest.IsolatedAsyncioTestCase):
    async def test_create_and_claim_once(self):
        p, storage, backend, http, cfg, now = make_provisioner()
        record, code = await p.create(
            "weather", "Weather Bot", "@alice:example.org", "@admin:example.org"
        )
        self.assertEqual(record.user_id, "@weather_bot:example.org")
        self.assertEqual(record.backend, "synapse")
        self.assertEqual(record.status, STATUS_ACTIVE)
        self.assertTrue(code.startswith("mbc_"))
        self.assertEqual(len(backend.created), 1)
        self.assertNotIn("tok-1", repr(storage.data))
        self.assertNotIn("tok-1", repr(record.to_dict()))

        payload = await p.claim(code)
        self.assertEqual(payload.access_token, "tok-1")
        self.assertEqual(payload.user_id, "@weather_bot:example.org")
        with self.assertRaises(ClaimError) as ctx:
            await p.claim(code)
        self.assertEqual(ctx.exception.code, "claim_invalid")

    async def _create_via_flow(
        self,
        *,
        leave=False,
        auto_join=None,
        fail_greeting=False,
        fail_leave=False,
    ):
        p, storage, backend, http, cfg, now = make_provisioner()
        if auto_join is not None:
            cfg.auto_join_rooms = auto_join
        http.fail_greeting = fail_greeting
        http.fail_leave = fail_leave
        delivery = FakeDelivery()
        flow = make_create_flow(p, http, cfg, delivery)
        result = await flow.create(
            CreateProjectRequest(
                project="weather",
                display_name="Weather Bot",
                creator="@alice:example.org",
                leave_auto_join_rooms=leave,
            ),
            SimpleNamespace(user_id="@admin:example.org"),
        )
        return p, storage, backend, http, cfg, now, delivery, flow, result

    async def test_create_flow_sends_greeting_with_temp_token(self):
        p, storage, backend, http, cfg, now, delivery, flow, result = (
            await self._create_via_flow()
        )

        self.assertEqual(backend.temp_calls, 1)
        self.assertEqual(backend.revoked_temp_calls, 1)
        self.assertEqual(len(http.room_bodies), 1)
        token, body = http.room_bodies[0]
        self.assertEqual(token, "temp-token")
        self.assertEqual(body["invite"], ["@alice:example.org"])
        self.assertEqual(body["name"], "Weather Bot")
        self.assertEqual(len(http.greetings), 1)
        self.assertEqual(http.greetings[0][2], "Welcome!")
        self.assertEqual(len(delivery.delivered), 1)
        self.assertEqual(result.record.project, "weather")

    async def test_create_flow_leaves_auto_join_rooms_first(self):
        p, storage, backend, http, cfg, now, delivery, flow, result = (
            await self._create_via_flow(
                leave=True,
                auto_join=["!auto:example.org"],
            )
        )

        self.assertFalse(result.record.keep_auto_join_rooms)
        self.assertEqual(http.events, ["leave", "greeting"])
        self.assertEqual(http.leaves[0][1], ("!auto:example.org",))
        self.assertEqual(backend.revoked_temp_calls, 1)

    async def test_create_flow_keeps_auto_join_rooms_by_default(self):
        p, storage, backend, http, cfg, now, delivery, flow, result = (
            await self._create_via_flow(auto_join=["!auto:example.org"])
        )

        self.assertTrue(result.record.keep_auto_join_rooms)
        self.assertEqual(http.events, ["greeting"])
        self.assertEqual(http.leaves, [])

    async def test_create_flow_auto_join_leave_failure_does_not_block_greeting(self):
        p, storage, backend, http, cfg, now, delivery, flow, result = (
            await self._create_via_flow(
                leave=True,
                auto_join=["!auto:example.org"],
                fail_leave=True,
            )
        )

        self.assertEqual(http.events, ["greeting"])
        self.assertEqual(backend.revoked_temp_calls, 1)

    async def test_create_flow_greeting_failure_does_not_block_delivery(self):
        p, storage, backend, http, cfg, now, delivery, flow, result = (
            await self._create_via_flow(fail_greeting=True)
        )

        self.assertEqual(http.events, [])
        self.assertEqual(backend.revoked_temp_calls, 1)
        self.assertEqual(len(delivery.delivered), 1)
        self.assertIn("greeting_failed", result.warnings)

    async def test_concurrent_claim_only_one_wins(self):
        p, storage, backend, http, cfg, now = make_provisioner()
        _, code = await p.create(
            "weather", "Weather Bot", "@alice:example.org", "@admin:example.org"
        )
        results = await asyncio.gather(
            p.claim(code), p.claim(code), return_exceptions=True
        )
        successes = [item for item in results if not isinstance(item, Exception)]
        failures = [item for item in results if isinstance(item, ClaimError)]
        self.assertEqual(len(successes), 1)
        self.assertEqual(len(failures), 1)

    async def test_expired_claim_is_cleaned_and_token_revoked(self):
        p, storage, backend, http, cfg, now = make_provisioner()
        record, code = await p.create(
            "weather", "Weather Bot", "@alice:example.org", "@admin:example.org"
        )
        claim = await p.store.get_claim(hash_code(code))
        self.assertIsNotNone(claim)
        claim.expires_at = now[0] - 1
        await p.store.save_claim(claim)
        now[0] += 10
        cleaned = await p.cleanup_expired()
        self.assertEqual(cleaned, 1)
        self.assertIn("weather", backend.revoke_calls)
        self.assertIsNone(await p.store.get_claim(hash_code(code)))
        updated = await p.get_project("weather")
        self.assertEqual(updated.status, STATUS_REVOKED)

    async def test_revoke_clears_claim(self):
        p, storage, backend, http, cfg, now = make_provisioner()
        _, code = await p.create(
            "weather", "Weather Bot", "@alice:example.org", "@admin:example.org"
        )
        record = await p.revoke("weather", "@admin:example.org")
        self.assertEqual(record.status, STATUS_REVOKED)
        self.assertIn("weather", backend.revoke_calls)
        self.assertIsNone(await p.store.get_claim(hash_code(code)))

    async def test_rename_applies_profile(self):
        p, storage, backend, http, cfg, now = make_provisioner()
        await p.create("weather", "Weather", "@alice:example.org", "@admin:example.org")
        record, applied, error = await p.rename(
            "weather", "New Weather", "@alice:example.org"
        )
        self.assertTrue(applied)
        self.assertEqual(error, "")
        self.assertEqual(record.display_name, "New Weather")
        self.assertGreaterEqual(len(http.profile_calls), 2)

    async def test_transfer_revokes_current_token(self):
        p, storage, backend, http, cfg, now = make_provisioner()
        await p.create("weather", "Weather", "@alice:example.org", "@admin:example.org")
        record = await p.transfer(
            "weather", "@bob:example.org", "@admin:example.org"
        )
        self.assertEqual(record.creator, "@bob:example.org")
        self.assertEqual(record.status, STATUS_REVOKED)
        self.assertIn("weather", backend.revoke_calls)
        self.assertEqual(await p.store.list_claims(), [])

    async def test_remote_owner_rejected(self):
        p, storage, backend, http, cfg, now = make_provisioner()
        with self.assertRaises(ProvisionError) as ctx:
            await p.create(
                "weather", "Weather", "@alice:remote.example", "@admin:example.org"
            )
        self.assertEqual(ctx.exception.code, "remote_owner_denied")

    async def test_reserved_localpart_rejected(self):
        p, storage, backend, http, cfg, now = make_provisioner()
        with self.assertRaises(ProvisionError) as ctx:
            await p.create("admin", "Admin", "@alice:example.org", "@admin:example.org")
        self.assertEqual(ctx.exception.code, "reserved_localpart")
        self.assertEqual(ctx.exception.params["localpart"], "admin_bot")

    async def test_existing_backend_user_rejected(self):
        p, storage, backend, http, cfg, now = make_provisioner()
        backend.existing = BackendUser(
            "@weather_bot:example.org", "weather_bot", "ref", False
        )
        with self.assertRaises(ProvisionError) as ctx:
            await p.create("weather", "Weather", "@alice:example.org", "@admin:example.org")
        self.assertEqual(ctx.exception.code, "localpart_taken")
        self.assertEqual(ctx.exception.params["user_id"], "@weather_bot:example.org")

    async def test_backend_mismatch_rejected_on_issue(self):
        p, storage, backend, http, cfg, now = make_provisioner()
        await p.create("weather", "Weather", "@alice:example.org", "@admin:example.org")
        backend.name = "mas"
        with self.assertRaises(ProvisionError) as ctx:
            await p.issue("weather", "@admin:example.org")
        self.assertEqual(ctx.exception.code, "backend_mismatch")
        self.assertEqual(ctx.exception.params["project"], "weather")

    async def test_profile_failure_does_not_block_token(self):
        p, storage, backend, http, cfg, now = make_provisioner()
        http.fail_profile = True
        record, code = await p.create(
            "weather", "Weather", "@alice:example.org", "@admin:example.org"
        )
        self.assertEqual(record.status, STATUS_ACTIVE)
        self.assertIn("profile:", record.last_error)
        payload = await p.claim(code)
        self.assertEqual(payload.access_token, "tok-1")

    async def test_list_is_filtered_for_non_admin(self):
        p, storage, backend, http, cfg, now = make_provisioner()
        await p.create("weather", "Weather", "@alice:example.org", "@admin:example.org")
        await p.create("news", "News", "@bob:example.org", "@admin:example.org")
        alice = await p.list_projects("@alice:example.org", False)
        admin = await p.list_projects("@admin:example.org", True)
        self.assertEqual([item.project for item in alice], ["weather"])
        self.assertEqual({item.project for item in admin}, {"weather", "news"})


class NamingTests(unittest.TestCase):
    def test_project_normalization(self):
        self.assertEqual(normalize_project("Weather"), "weather")
        with self.assertRaises(ProvisionError):
            normalize_project("天气")
        with self.assertRaises(ProvisionError):
            normalize_project("../evil")

    def test_localpart_suffix(self):
        self.assertEqual(localpart_for("weather", "_bot"), "weather_bot")
        self.assertEqual(localpart_for("weatherbot", "_bot"), "weatherbot")
        self.assertEqual(localpart_for("weather-bot", "_bot"), "weather-bot")
        with self.assertRaises(ProvisionError):
            localpart_for("weather", "_service")


if __name__ == "__main__":
    unittest.main()
