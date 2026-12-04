"""Runtime composition-root tests with fake collaborators."""

from __future__ import annotations

import copy
import unittest

from MatrixMetaBot.config import MasConfig, MatrixMetaBotConfig
from MatrixMetaBot.Runtime import Runtime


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


class FakeContext:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakeAccount:
    homeserver = "https://matrix.example.org"


class FakeAdapter:
    enabled_accounts = {"meta": FakeAccount()}

    async def call_api(self, endpoint, method="GET", account_id=None, **kwargs):
        if endpoint.endswith("/account/whoami"):
            return {"status": "ok", "data": {"user_id": "@meta:example.org"}}
        return {"status": "ok", "data": {"name": "@meta:example.org"}}


class FakeAdapterRegistry:
    def __init__(self):
        self.adapter = FakeAdapter()

    def get(self, name):
        return self.adapter if name == "matrix" else None


class FakeRouter:
    def get_module_urls(self, name):
        return {"base_url": "https://bot.example.org"}


class FakeLogger:
    def __init__(self):
        self.messages = []

    def info(self, *args, **kwargs):
        self.messages.append(("info", args))

    def warning(self, *args, **kwargs):
        self.messages.append(("warning", args))


class FakeResponse:
    def __init__(self, status, payload):
        self.status = status
        self.payload = payload

    async def json(self):
        return self.payload


class FakeHTTPClient:
    async def post(self, url, **kwargs):
        if url.endswith("/oauth2/registration"):
            return FakeResponse(
                201,
                {
                    "client_id": "01DYNAMICCLIENT",
                    "client_secret": "dynamic-secret",
                },
            )
        return FakeResponse(200, {})


class FakeSDK:
    def __init__(self):
        self.storage = FakeStorage()
        self.adapter = FakeAdapterRegistry()
        self.router = FakeRouter()
        self.logger = FakeLogger()
        self.client = FakeHTTPClient()


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_wires_collaborators_and_caches_policy(self):
        cfg = MatrixMetaBotConfig(admin_account="meta")
        sdk = FakeSDK()
        runtime = Runtime(
            sdk=sdk,
            logger=sdk.logger,
            config_getter=lambda: cfg,
            module_name="MatrixMetaBot",
            translate=lambda key, **kwargs: key,
        )

        runtime.start()

        self.assertIsNotNone(runtime.provisioner)
        self.assertIsNotNone(runtime.projects)
        self.assertIsNotNone(runtime.delivery)
        self.assertIsNotNone(runtime.web)
        self.assertIsNotNone(runtime.guard)
        self.assertIsNotNone(runtime.create_flow)
        self.assertEqual(runtime.policy.admin_account, "meta")
        self.assertEqual(
            runtime.matrix_context(),
            (sdk.adapter.adapter, "meta", "https://matrix.example.org"),
        )

        cfg.public_base_url = "https://changed.example.org"
        self.assertEqual(runtime.policy.public_base_url, "")
        runtime.refresh()
        self.assertEqual(
            runtime.policy.public_base_url,
            "https://changed.example.org",
        )

    async def test_vault_and_http_are_rebuilt_after_refresh(self):
        cfg = MatrixMetaBotConfig(admin_account="meta", secret_key="first")
        sdk = FakeSDK()
        runtime = Runtime(
            sdk=sdk,
            logger=sdk.logger,
            config_getter=lambda: cfg,
            module_name="MatrixMetaBot",
            translate=lambda key, **kwargs: key,
        )
        runtime.start()

        first_vault = runtime.get_vault()
        first_http = runtime.get_http()
        cfg.secret_key = "second"
        cfg.public_base_url = "https://changed.example.org"
        runtime.refresh()

        self.assertIsNot(runtime.get_vault(), first_vault)
        self.assertIsNot(runtime.get_http(), first_http)
        self.assertEqual(runtime.policy.secret_key, "second")

    async def test_backend_is_cached_until_refresh(self):
        cfg = MatrixMetaBotConfig(admin_account="meta")
        sdk = FakeSDK()
        runtime = Runtime(
            sdk=sdk,
            logger=sdk.logger,
            config_getter=lambda: cfg,
            module_name="MatrixMetaBot",
            translate=lambda key, **kwargs: key,
        )
        runtime.start()

        first = await runtime.get_backend()
        second = await runtime.get_backend()
        self.assertIs(first, second)
        runtime.refresh()
        third = await runtime.get_backend()
        self.assertIsNot(first, third)

    async def test_mas_client_status_registers_dynamic_client_by_default(self):
        cfg = MatrixMetaBotConfig(
            public_base_url="https://bot.example.org",
            mas=MasConfig(base_url="https://mas.example.com"),
        )
        sdk = FakeSDK()
        runtime = Runtime(
            sdk=sdk,
            logger=sdk.logger,
            config_getter=lambda: cfg,
            module_name="MatrixMetaBot",
            translate=lambda key, **kwargs: key,
        )
        runtime.start()

        info = await runtime.mas_client_status(register=True)

        self.assertEqual(info["mode"], "dynamic")
        self.assertTrue(info["registered"])
        self.assertEqual(info["client_id"], "01DYNAMICCLIENT")
        self.assertEqual(
            sdk.storage.data["MatrixMetaBot:mas:oauth-client"]["client_id"],
            "01DYNAMICCLIENT",
        )

    async def test_close_marks_runtime_closed(self):
        cfg = MatrixMetaBotConfig(admin_account="meta")
        sdk = FakeSDK()
        runtime = Runtime(
            sdk=sdk,
            logger=sdk.logger,
            config_getter=lambda: cfg,
            module_name="MatrixMetaBot",
            translate=lambda key, **kwargs: key,
        )
        runtime.start()
        await runtime.close()
        self.assertTrue(runtime.closed)


if __name__ == "__main__":
    unittest.main()
