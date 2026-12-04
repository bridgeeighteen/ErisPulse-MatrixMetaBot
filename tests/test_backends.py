"""Backend factory and pure parsing tests."""

from __future__ import annotations

import unittest
from datetime import datetime, timezone
from urllib.parse import unquote

from MatrixMetaBot.Backends import (
    MasBackend,
    SynapseBackend,
    _iso_to_ts,
    select_backend,
)
from MatrixMetaBot.config import MasConfig, MatrixMetaBotConfig, mas_is_partial
from MatrixMetaBot.models import BackendError, ConfigError
from MatrixMetaBot.ProvisioningPolicy import ProvisioningPolicy


class FakeHTTP:
    homeserver = "https://matrix.example.org"


class FakeAdapter:
    def __init__(self):
        self.calls = []
        self.user_put_status = 201
        self.user_admin = False

    async def call_api(self, endpoint, method="POST", account_id=None, **params):
        self.calls.append((endpoint, method, params))
        if endpoint.endswith("/devices"):
            return {"status": "ok", "data": {"devices": [{"device_id": "A"}, {"device_id": "B"}]}}
        if endpoint.endswith("/login"):
            return {"status": "ok", "data": {"access_token": "temp-token"}}
        if method == "PUT" and "/_synapse/admin/v2/users/" in endpoint:
            return {
                "status": "ok",
                "data": {"name": unquote(endpoint.rsplit("/", 1)[-1])},
                "http_status": self.user_put_status,
            }
        if method == "GET" and "/_synapse/admin/v2/users/" in endpoint:
            return {
                "status": "ok",
                "data": {
                    "name": unquote(endpoint.rsplit("/", 1)[-1]),
                    "admin": self.user_admin,
                },
            }
        return {"status": "ok", "data": {}}


class BackendFactoryTests(unittest.TestCase):
    def test_auto_uses_synapse_without_mas(self):
        cfg = MatrixMetaBotConfig()
        backend = select_backend(
            object(), object(), "meta", ProvisioningPolicy.from_config(cfg), FakeHTTP()
        )
        self.assertIsInstance(backend, SynapseBackend)

    def test_auto_uses_mas_when_complete(self):
        cfg = MatrixMetaBotConfig(
            mas=MasConfig(
                base_url="https://mas.example",
                client_id="id",
                client_secret="secret",
            )
        )
        backend = select_backend(
            object(), object(), "meta", ProvisioningPolicy.from_config(cfg), FakeHTTP()
        )
        self.assertIsInstance(backend, MasBackend)

    def test_auto_uses_mas_with_dynamic_client(self):
        cfg = MatrixMetaBotConfig(
            mas=MasConfig(
                base_url="https://mas.example",
                dynamic_client=True,
            )
        )
        backend = select_backend(
            object(), object(), "meta", ProvisioningPolicy.from_config(cfg), FakeHTTP()
        )
        self.assertIsInstance(backend, MasBackend)

    def test_partial_mas_is_config_error_when_dynamic_is_disabled(self):
        cfg = MatrixMetaBotConfig(
            mas=MasConfig(
                base_url="https://mas.example",
                client_id="id",
                dynamic_client=False,
            )
        )
        self.assertTrue(mas_is_partial(cfg.mas))
        with self.assertRaises(ConfigError):
            select_backend(
                object(),
                object(),
                "meta",
                ProvisioningPolicy.from_config(cfg),
                FakeHTTP(),
            )

    def test_dynamic_mas_without_base_url_is_config_error(self):
        cfg = MatrixMetaBotConfig(
            backend="mas",
            mas=MasConfig(dynamic_client=True),
        )
        with self.assertRaises(ConfigError):
            select_backend(
                object(),
                object(),
                "meta",
                ProvisioningPolicy.from_config(cfg),
                FakeHTTP(),
            )

    def test_explicit_mas_requires_complete_config(self):
        cfg = MatrixMetaBotConfig(backend="mas")
        with self.assertRaises(ConfigError):
            select_backend(
                object(),
                object(),
                "meta",
                ProvisioningPolicy.from_config(cfg),
                FakeHTTP(),
            )


class MasParsingTests(unittest.TestCase):
    def make_backend(self):
        cfg = MatrixMetaBotConfig(
            mas=MasConfig(
                base_url="https://mas.example",
                client_id="id",
                client_secret="secret",
            )
        )
        return MasBackend(
            object(),
            object(),
            "meta",
            ProvisioningPolicy.from_config(cfg),
            FakeHTTP(),
        )

    def test_scope_candidates(self):
        backend = self.make_backend()
        scopes = backend._scope_candidates("META-0123456789ABCDEF")
        self.assertEqual(
            scopes[0],
            "urn:matrix:client:api:* "
            "urn:matrix:client:device:META-0123456789ABCDEF",
        )
        self.assertIn(
            "urn:matrix:org.matrix.msc2967.client:device:META-0123456789ABCDEF",
            scopes[1],
        )

    def test_device_id_validation(self):
        backend = self.make_backend()
        with self.assertRaises(ConfigError):
            backend._scope_candidates("META_BAD")
        with self.assertRaises(ConfigError):
            backend._scope_candidates("short")

    def test_parse_session(self):
        backend = self.make_backend()
        payload = {
            "data": {
                "id": "01SESSION",
                "attributes": {
                    "access_token": "mpt_abc",
                    "expires_at": "2030-01-02T03:04:05Z",
                },
            }
        }
        issued = backend._parse_session(payload, "META-0123456789ABCDEF")
        self.assertEqual(issued.access_token, "mpt_abc")
        self.assertEqual(issued.token_ref, "01SESSION")
        self.assertEqual(issued.device_id, "META-0123456789ABCDEF")
        self.assertIsNotNone(issued.expires_at)

    def test_parse_session_missing_token(self):
        backend = self.make_backend()
        with self.assertRaises(BackendError):
            backend._parse_session({"data": {"id": "x", "attributes": {}}}, "META-0123456789ABCDEF")

    def test_iso_parse(self):
        ts = _iso_to_ts("2030-01-02T03:04:05Z")
        self.assertIsNotNone(ts)
        dt = datetime.fromtimestamp(ts, tz=timezone.utc)
        self.assertEqual(dt.year, 2030)
        self.assertIsNone(_iso_to_ts(""))
        self.assertIsNone(_iso_to_ts("not-a-date"))


class SynapseParsingTests(unittest.IsolatedAsyncioTestCase):
    def make_backend(self, adapter):
        return SynapseBackend(
            object(),
            adapter,
            "meta",
            ProvisioningPolicy.from_config(MatrixMetaBotConfig()),
            FakeHTTP(),
        )

    async def test_create_user_treats_http_200_as_existing(self):
        adapter = FakeAdapter()
        adapter.user_put_status = 200
        backend = self.make_backend(adapter)

        with self.assertRaises(BackendError) as ctx:
            await backend.create_user("weather_bot", "@weather_bot:example.org")

        self.assertEqual(ctx.exception.code, "localpart_taken")

    async def test_create_user_accepts_http_201(self):
        adapter = FakeAdapter()
        backend = self.make_backend(adapter)

        user = await backend.create_user("weather_bot", "@weather_bot:example.org")

        self.assertEqual(user.user_id, "@weather_bot:example.org")

    async def test_created_admin_user_is_deactivated(self):
        adapter = FakeAdapter()
        adapter.user_admin = True
        backend = self.make_backend(adapter)

        with self.assertRaises(BackendError) as ctx:
            await backend.create_user("weather_bot", "@weather_bot:example.org")

        self.assertEqual(ctx.exception.code, "admin_user_created")
        self.assertTrue(
            any(
                method == "POST" and "/deactivate/" in endpoint
                for endpoint, method, _params in adapter.calls
            )
        )

    async def test_device_list_and_temp_token(self):
        adapter = FakeAdapter()
        cfg = MatrixMetaBotConfig()
        backend = SynapseBackend(
            object(),
            adapter,
            "meta",
            ProvisioningPolicy.from_config(cfg),
            FakeHTTP(),
        )
        devices = await backend._list_devices("@weather_bot:example.org")
        self.assertEqual(devices, ["A", "B"])
        temp = await backend.mint_profile_token(
            type("R", (), {"user_id": "@weather_bot:example.org", "project": "weather"})()
        )
        self.assertEqual(temp.access_token, "temp-token")
        self.assertEqual(temp.kind, "logout")


if __name__ == "__main__":
    unittest.main()
