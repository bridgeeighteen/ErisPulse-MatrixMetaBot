"""MAS backend session lifecycle with a fake HTTP client."""

from __future__ import annotations

import json
import unittest

from MatrixMetaBot.Backends import MasBackend
from MatrixMetaBot.config import MasConfig, MatrixMetaBotConfig
from MatrixMetaBot.models import ProjectRecord
from MatrixMetaBot.ProvisioningPolicy import ProvisioningPolicy


class FakeResponse:
    def __init__(self, status: int, payload: dict):
        self.status = status
        self._payload = payload

    async def json(self):
        return self._payload

    async def text(self):
        return json.dumps(self._payload)


class FakeClient:
    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []
        self.sessions: dict[str, dict] = {}
        self.regenerate_status = 201

    async def post(self, url: str, **kwargs):
        self.calls.append(("POST", url, kwargs))
        if url.endswith("/oauth2/token"):
            return FakeResponse(200, {"access_token": "mas-admin", "expires_in": 3600})
        if url.endswith("/api/admin/v1/users"):
            username = (kwargs.get("json") or {}).get("username", "weather_bot")
            return FakeResponse(
                201,
                {
                    "data": {
                        "id": "01USER",
                        "attributes": {"username": username, "admin": False},
                    }
                },
            )
        if url.endswith("/api/admin/v1/personal-sessions"):
            session_id = f"01SESSION{len(self.sessions) + 1}"
            self.sessions[session_id] = kwargs.get("json") or {}
            return FakeResponse(
                201,
                {
                    "data": {
                        "id": session_id,
                        "attributes": {"access_token": f"mpt_{session_id}", "expires_at": None},
                    }
                },
            )
        if "/personal-sessions/" in url and url.endswith("/regenerate"):
            if self.regenerate_status != 201:
                return FakeResponse(
                    self.regenerate_status,
                    {"errors": [{"title": "Session not valid"}]},
                )
            session_id = url.split("/")[-2]
            return FakeResponse(
                201,
                {
                    "data": {
                        "id": session_id,
                        "attributes": {
                            "access_token": f"mpt_regen_{session_id}",
                            "expires_at": None,
                        },
                    }
                },
            )
        if "/personal-sessions/" in url and url.endswith("/revoke"):
            return FakeResponse(200, {"data": {}})
        if url.endswith("/deactivate"):
            return FakeResponse(200, {"data": {}})
        return FakeResponse(200, {})

    async def get(self, url: str, **kwargs):
        self.calls.append(("GET", url, kwargs))
        if (kwargs.get("params") or {}).get("page[first]"):
            return FakeResponse(200, {"data": []})
        if "/by-username/" in url:
            return FakeResponse(404, {"errors": [{"title": "not found"}]})
        return FakeResponse(200, {})


class FakeAdapter:
    async def call_api(self, endpoint, method="GET", account_id=None, **kwargs):
        return {"status": "ok", "data": {"user_id": "@meta:example.org"}}


class MasFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = FakeClient()
        self.sdk = type("SDK", (), {"client": self.client})()
        cfg = MatrixMetaBotConfig(
            mas=MasConfig(
                base_url="https://mas.example",
                client_id="id",
                client_secret="secret",
            )
        )
        self.backend = MasBackend(
            self.sdk,
            FakeAdapter(),
            "meta",
            ProvisioningPolicy.from_config(cfg),
            type("HTTP", (), {"homeserver": "https://matrix.example.org"})(),
        )
        await self.backend.prepare()

    async def _make_record(self) -> ProjectRecord:
        user = await self.backend.create_user(
            "weather_bot", "@weather_bot:example.org"
        )
        self.assertEqual(user.backend_ref, "01USER")
        return ProjectRecord(
            project="weather",
            backend="mas",
            server_name="example.org",
            user_id=user.user_id,
            localpart=user.localpart,
            backend_user_ref=user.backend_ref,
            creator="@alice:example.org",
            display_name="Weather",
            created_by="@admin:example.org",
            created_at=0,
            device_id="META-0123456789ABCDEF",
        )

    async def test_user_session_profile_and_delete(self):
        record = await self._make_record()
        first = await self.backend.issue_token(record)
        self.assertTrue(first.access_token.startswith("mpt_"))
        self.assertTrue(first.token_ref.startswith("01SESSION"))
        record.token_ref = first.token_ref

        second = await self.backend.issue_token(record)
        self.assertTrue(second.access_token.startswith("mpt_regen_"))
        self.assertEqual(second.token_ref, first.token_ref)

        temp = await self.backend.mint_profile_token(record)
        self.assertEqual(temp.kind, "mas-session")
        await self.backend.revoke_profile_token(temp)
        await self.backend.revoke_token(record)
        await self.backend.deactivate_user(record)

        urls = [call[1] for call in self.client.calls]
        self.assertTrue(any(url.endswith("/personal-sessions") for url in urls))
        self.assertTrue(any("/regenerate" in url for url in urls))
        self.assertTrue(any(url.endswith("/deactivate") for url in urls))

    async def test_invalid_regenerated_session_falls_back_to_new_session(self):
        record = await self._make_record()
        record.token_ref = "01REVOKED"
        self.client.regenerate_status = 422

        issued = await self.backend.issue_token(record)

        self.assertTrue(issued.token_ref.startswith("01SESSION"))
        self.assertNotEqual(issued.token_ref, "01REVOKED")

    async def test_foreign_session_falls_back_to_new_session(self):
        record = await self._make_record()
        record.token_ref = "01OTHERCLIENT"
        self.client.regenerate_status = 403

        issued = await self.backend.issue_token(record)

        self.assertTrue(issued.token_ref.startswith("01SESSION"))
        self.assertNotEqual(issued.token_ref, "01OTHERCLIENT")

    async def test_query_parameters_are_sent_separately(self):
        record = await self._make_record()
        record.token_ref = "01SESSION1"

        await self.backend.revoke_token(record)

        get_calls = [call for call in self.client.calls if call[0] == "GET"]
        prepared = next(
            call for call in get_calls if call[1].endswith("/api/admin/v1/users")
        )
        self.assertEqual(prepared[2]["params"], {"page[first]": "1"})

        sessions = next(
            call
            for call in get_calls
            if call[1].endswith("/api/admin/v1/personal-sessions")
        )
        self.assertEqual(
            sessions[2]["params"],
            {
                "filter[actor_user]": "01USER",
                "filter[status]": "active",
                "page[first]": "100",
            },
        )
        self.assertNotIn("?", sessions[1])


if __name__ == "__main__":
    unittest.main()
