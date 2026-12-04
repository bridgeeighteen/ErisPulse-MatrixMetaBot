"""MAS dynamic OAuth client registration (RFC 7591)."""

from __future__ import annotations

import base64
import unittest

from MatrixMetaBot.Backends import MasBackend
from MatrixMetaBot.config import MasConfig, MatrixMetaBotConfig
from MatrixMetaBot.models import BackendError
from MatrixMetaBot.ProvisioningPolicy import ProvisioningPolicy

CLIENT_KEY = "MatrixMetaBot:mas:oauth-client"


class FakeResponse:
    def __init__(self, status: int, payload: dict):
        self.status = status
        self._payload = payload

    async def json(self):
        return self._payload


class FakeStorage:
    def __init__(self):
        self.data: dict[str, object] = {}

    async def aget(self, key: str):
        return self.data.get(key)

    async def aset(self, key: str, value: object) -> None:
        self.data[key] = value


class FakeVault:
    def encrypt(self, value: str) -> str:
        return "enc:" + value

    def decrypt(self, value: str) -> str:
        if not value.startswith("enc:"):
            raise ValueError("bad ciphertext")
        return value[4:]


class FakeLogger:
    def __init__(self):
        self.entries: list[tuple[str, str, tuple]] = []

    def info(self, message, *args):
        self.entries.append(("info", message, args))

    def warning(self, message, *args):
        self.entries.append(("warning", message, args))

    def error(self, message, *args):
        self.entries.append(("error", message, args))


class FakeClient:
    def __init__(self):
        self.registration_bodies: list[dict] = []
        self.token_requests: list[dict] = []
        self.registration_status = 201
        self.registrations = 0
        self.accepted: tuple[str, str] | None = None
        self.token_failure: tuple[int, dict] | None = None

    async def post(self, url: str, **kwargs):
        if url.endswith("/oauth2/registration"):
            self.registration_bodies.append(kwargs.get("json") or {})
            if self.registration_status != 201:
                return FakeResponse(
                    self.registration_status,
                    {
                        "error": "invalid_client_metadata",
                        "error_description": "denied by policy",
                    },
                )
            self.registrations += 1
            creds = (
                f"01DYNAMICCLIENT{self.registrations}",
                f"dynamic-secret-{self.registrations}",
            )
            self.accepted = creds
            return FakeResponse(
                201,
                {
                    "client_id": creds[0],
                    "client_secret": creds[1],
                    "client_id_issued_at": 0,
                },
            )
        if url.endswith("/oauth2/token"):
            self.token_requests.append(kwargs)
            if self.token_failure is not None:
                return FakeResponse(*self.token_failure)
            auth = (kwargs.get("headers") or {}).get("Authorization", "")
            supplied: tuple[str, str] | None = None
            if auth.startswith("Basic "):
                raw = base64.b64decode(auth.split(" ", 1)[1]).decode("utf-8")
                client_id, _, client_secret = raw.partition(":")
                supplied = (client_id, client_secret)
            elif "client_id" in (kwargs.get("data") or {}):
                supplied = (
                    kwargs["data"].get("client_id"),
                    kwargs["data"].get("client_secret"),
                )
            if self.accepted is not None and supplied != self.accepted:
                return FakeResponse(401, {"error": "invalid_client"})
            return FakeResponse(
                200, {"access_token": "mas-admin-token", "expires_in": 3600}
            )
        if url.endswith("/api/admin/v1/users"):
            return FakeResponse(200, {"data": []})
        return FakeResponse(200, {})

    async def get(self, url: str, **kwargs):
        return FakeResponse(200, {"data": []})


class FakeAdapter:
    async def call_api(self, endpoint, method="GET", account_id=None, **kwargs):
        return {"status": "ok", "data": {"user_id": "@meta:example.org"}}


class FakeHTTP:
    homeserver = "https://matrix.example.org"


class MasDynamicClientTests(unittest.IsolatedAsyncioTestCase):
    def make_backend(
        self,
        *,
        storage: FakeStorage,
        client: FakeClient,
        public_base_url: str = "https://bot.example.com",
        **mas_kwargs,
    ) -> MasBackend:
        cfg = MatrixMetaBotConfig(
            public_base_url=public_base_url,
            mas=MasConfig(
                base_url="https://mas.example.com",
                dynamic_client=True,
                **mas_kwargs,
            ),
        )
        sdk = type(
            "SDK",
            (),
            {"client": client, "storage": storage},
        )()
        return MasBackend(
            sdk,
            FakeAdapter(),
            "meta",
            ProvisioningPolicy.from_config(cfg),
            FakeHTTP(),
            logger=FakeLogger(),
            vault_getter=lambda: FakeVault(),
        )

    async def test_dynamic_registration_is_persisted_and_reused(self):
        storage = FakeStorage()
        client = FakeClient()
        backend = self.make_backend(storage=storage, client=client)

        await backend.prepare()

        self.assertEqual(client.registrations, 1)
        body = client.registration_bodies[0]
        self.assertEqual(body["grant_types"], ["client_credentials"])
        self.assertEqual(body["response_types"], [])
        self.assertEqual(body["redirect_uris"], [])
        self.assertEqual(body["client_uri"], "https://bot.example.com")
        self.assertEqual(
            body["token_endpoint_auth_method"], "client_secret_basic"
        )
        self.assertNotIn("scope", body)

        stored = storage.data[CLIENT_KEY]
        self.assertEqual(stored["client_id"], "01DYNAMICCLIENT1")
        self.assertEqual(stored["client_secret_enc"], "enc:dynamic-secret-1")
        self.assertNotIn("client_secret", stored)

        token_headers = client.token_requests[0]["headers"]
        raw = base64.b64decode(
            token_headers["Authorization"].split(" ", 1)[1]
        ).decode("utf-8")
        self.assertEqual(raw, "01DYNAMICCLIENT1:dynamic-secret-1")

        # 第二个后端复用持久化凭据，不再注册新客户端。
        second = self.make_backend(storage=storage, client=client)
        await second.prepare()
        self.assertEqual(client.registrations, 1)
        self.assertEqual(len(client.token_requests), 2)

    async def test_status_can_register_without_calling_admin_api(self):
        client = FakeClient()
        backend = self.make_backend(storage=FakeStorage(), client=client)

        not_registered = await backend.mas_client_status(register=False)
        self.assertEqual(not_registered["mode"], "dynamic")
        self.assertFalse(not_registered["registered"])
        self.assertEqual(client.registrations, 0)

        info = await backend.mas_client_status(register=True)
        self.assertEqual(info["mode"], "dynamic")
        self.assertTrue(info["registered"])
        self.assertEqual(info["client_id"], "01DYNAMICCLIENT1")
        self.assertEqual(client.registrations, 1)
        self.assertEqual(client.token_requests, [])

    async def test_static_credentials_take_precedence(self):
        storage = FakeStorage()
        client = FakeClient()
        backend = self.make_backend(
            storage=storage,
            client=client,
            client_id="static-id",
            client_secret="static-secret",
        )

        await backend.prepare()

        self.assertEqual(client.registrations, 0)
        self.assertNotIn(CLIENT_KEY, storage.data)
        raw = base64.b64decode(
            client.token_requests[0]["headers"]["Authorization"].split(" ", 1)[1]
        ).decode("utf-8")
        self.assertEqual(raw, "static-id:static-secret")

    async def test_client_secret_post_registration(self):
        client = FakeClient()
        backend = self.make_backend(
            storage=FakeStorage(),
            client=client,
            client_auth_method="post",
        )

        await backend.prepare()

        self.assertEqual(
            client.registration_bodies[0]["token_endpoint_auth_method"],
            "client_secret_post",
        )
        data = client.token_requests[0]["data"]
        self.assertEqual(data["client_id"], "01DYNAMICCLIENT1")
        self.assertEqual(data["client_secret"], "dynamic-secret-1")
        self.assertNotIn("Authorization", client.token_requests[0]["headers"])

    async def test_registration_failure_keeps_error_code(self):
        client = FakeClient()
        client.registration_status = 400
        backend = self.make_backend(storage=FakeStorage(), client=client)

        with self.assertRaises(BackendError) as ctx:
            await backend.prepare()
        self.assertEqual(ctx.exception.code, "mas_client_registration_failed")
        self.assertIn("denied by policy", str(ctx.exception))

    async def test_dynamic_client_without_admin_policy_gets_actionable_error(self):
        client = FakeClient()
        client.token_failure = (
            400,
            {
                "error": "invalid_scope",
                "error_description": "scope 'urn:mas:admin' requires admin privileges",
            },
        )
        backend = self.make_backend(storage=FakeStorage(), client=client)

        with self.assertRaises(BackendError) as ctx:
            await backend.prepare()
        self.assertEqual(ctx.exception.code, "mas_client_not_admin")
        self.assertEqual(
            ctx.exception.params["client_id"], "01DYNAMICCLIENT1"
        )

    async def test_invalid_stored_client_is_registered_again(self):
        storage = FakeStorage()
        client = FakeClient()
        first = self.make_backend(storage=storage, client=client)
        await first.prepare()
        self.assertEqual(client.registrations, 1)

        client.accepted = ("gone", "gone")
        second = self.make_backend(storage=storage, client=client)
        await second.prepare()

        self.assertEqual(client.registrations, 2)
        self.assertEqual(
            storage.data[CLIENT_KEY]["client_id"], "01DYNAMICCLIENT2"
        )
        self.assertEqual(
            storage.data[CLIENT_KEY]["client_secret_enc"],
            "enc:dynamic-secret-2",
        )

    def test_dynamic_settings_change_backend_signature(self):
        base = ProvisioningPolicy.from_config(MatrixMetaBotConfig())
        changed = ProvisioningPolicy.from_config(
            MatrixMetaBotConfig(
                public_base_url="https://bot.example.com",
                mas=MasConfig(
                    base_url="https://mas.example.com",
                    dynamic_client=True,
                ),
            )
        )
        self.assertNotEqual(base.signature(), changed.signature())
        self.assertTrue(changed.mas_configured)


if __name__ == "__main__":
    unittest.main()
