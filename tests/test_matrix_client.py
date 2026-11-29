"""Matrix Client-Server API wrapper tests."""

from __future__ import annotations

import unittest

from MatrixMetaBot.MatrixClient import MatrixHTTP, _is_mxc
from MatrixMetaBot.models import MatrixHTTPError


class FakeResponse:
    def __init__(
        self,
        status: int,
        payload: dict | None = None,
        *,
        headers: dict[str, str] | None = None,
        url: str = "",
        data: bytes = b"",
    ):
        self.status = status
        self._payload = payload or {}
        self.headers = headers or {}
        self.url = url
        self._data = data

    async def json(self):
        return self._payload

    async def text(self):
        return str(self._payload)

    async def read(self):
        return self._data


class FakeClient:
    def __init__(self):
        self.calls: list[tuple[str, str, dict]] = []
        self.response = FakeResponse(200, {})
        self.put_response = FakeResponse(200, {})

    async def post(self, url: str, **kwargs):
        self.calls.append(("POST", url, kwargs))
        return self.response

    async def put(self, url: str, **kwargs):
        self.calls.append(("PUT", url, kwargs))
        return self.put_response

    async def get(self, url: str, **kwargs):
        self.calls.append(("GET", url, kwargs))
        return self.response


class RoutingClient(FakeClient):
    def __init__(self):
        super().__init__()
        self.get_routes: dict[str, FakeResponse] = {}
        self.post_routes: dict[str, FakeResponse] = {}

    async def get(self, url: str, **kwargs):
        self.calls.append(("GET", url, kwargs))
        for fragment, response in self.get_routes.items():
            if fragment in url:
                return response
        return FakeResponse(404, {})

    async def post(self, url: str, **kwargs):
        self.calls.append(("POST", url, kwargs))
        for fragment, response in self.post_routes.items():
            if fragment in url:
                return response
        return FakeResponse(404, {})


class MatrixHTTPTests(unittest.IsolatedAsyncioTestCase):
    def make_http(self, client: FakeClient) -> MatrixHTTP:
        sdk = type("SDK", (), {"client": client})()
        return MatrixHTTP(sdk, "https://matrix.example.org")

    async def test_create_room_disables_retries_and_sets_history_visibility(self):
        client = FakeClient()
        client.response = FakeResponse(200, {"room_id": "!room:example.org"})
        http = self.make_http(client)

        room_id = await http.create_room(
            "token",
            invite=["@alice:example.org"],
            name="Control",
        )

        self.assertEqual(room_id, "!room:example.org")
        _method, _url, kwargs = client.calls[0]
        self.assertEqual(kwargs["max_retries"], 0)
        self.assertEqual(
            kwargs["json"]["initial_state"],
            [
                {
                    "type": "m.room.history_visibility",
                    "state_key": "",
                    "content": {"history_visibility": "invited"},
                }
            ],
        )

    async def test_send_direct_message_creates_dm_and_sends_notice(self):
        client = FakeClient()
        client.response = FakeResponse(200, {"room_id": "!dm:example.org"})
        client.put_response = FakeResponse(200, {"event_id": "$greeting"})
        http = self.make_http(client)

        room_id = await http.send_direct_message(
            "temp-token",
            "@alice:example.org",
            "Welcome!",
            name="Weather Bot",
            topic="MatrixMetaBot project bot",
        )

        self.assertEqual(room_id, "!dm:example.org")
        create_method, create_url, create_kwargs = client.calls[0]
        self.assertEqual(create_method, "POST")
        self.assertEqual(create_url, "https://matrix.example.org/_matrix/client/v3/createRoom")
        self.assertEqual(create_kwargs["json"]["invite"], ["@alice:example.org"])
        self.assertTrue(create_kwargs["json"]["is_direct"])
        self.assertEqual(create_kwargs["json"]["name"], "Weather Bot")
        self.assertEqual(create_kwargs["max_retries"], 0)
        self.assertEqual(
            create_kwargs["json"]["initial_state"][0]["content"]["history_visibility"],
            "invited",
        )

        send_method, send_url, send_kwargs = client.calls[1]
        self.assertEqual(send_method, "PUT")
        self.assertIn(
            "/_matrix/client/v3/rooms/%21dm%3Aexample.org/send/m.room.message/",
            send_url,
        )
        self.assertEqual(send_kwargs["json"], {"msgtype": "m.notice", "body": "Welcome!"})
        self.assertEqual(
            send_kwargs["headers"]["Authorization"],
            "Bearer temp-token",
        )

    async def test_upload_media_disables_retries(self):
        client = FakeClient()
        client.response = FakeResponse(200, {"content_uri": "mxc://example.org/media"})
        http = self.make_http(client)

        mxc = await http.upload_media("token", b"image", "image/png")

        self.assertEqual(mxc, "mxc://example.org/media")
        _method, _url, kwargs = client.calls[0]
        self.assertEqual(kwargs["max_retries"], 0)
        self.assertEqual(kwargs["data"], b"image")

    def test_mxc_requires_server_and_media_id(self):
        self.assertTrue(_is_mxc("mxc://example.org/media"))
        self.assertFalse(_is_mxc("mxc:///media"))
        self.assertFalse(_is_mxc("mxc://example.org/"))
        self.assertFalse(_is_mxc("https://example.org/media"))

    async def test_joined_rooms_and_room_alias_resolution(self):
        client = FakeClient()
        client.response = FakeResponse(
            200, {"joined_rooms": ["!room:example.org", "invalid"]}
        )
        http = self.make_http(client)
        self.assertEqual(await http.joined_rooms("token"), ["!room:example.org"])

        client.response = FakeResponse(200, {"room_id": "!auto:example.org"})
        room_id = await http.resolve_room_alias("token", "#auto:example.org")
        self.assertEqual(room_id, "!auto:example.org")
        self.assertIn(
            "/_matrix/client/v3/directory/room/%23auto%3Aexample.org",
            client.calls[-1][1],
        )

    async def test_leave_configured_rooms_uses_joined_rooms_and_aliases(self):
        client = RoutingClient()
        client.get_routes = {
            "/joined_rooms": FakeResponse(
                200,
                {
                    "joined_rooms": [
                        "!auto:example.org",
                        "!other:example.org",
                    ]
                },
            ),
            "/directory/room/%23auto%3Aexample.org": FakeResponse(
                200, {"room_id": "!auto:example.org"}
            ),
        }
        client.post_routes = {
            "/rooms/%21auto%3Aexample.org/leave": FakeResponse(200, {})
        }
        http = self.make_http(client)

        left, failed = await http.leave_configured_rooms(
            "token",
            ["#auto:example.org", "!missing:example.org"],
        )

        self.assertEqual(left, ["!auto:example.org"])
        self.assertEqual(failed, [])
        leave_calls = [
            call for call in client.calls if call[0] == "POST"
        ]
        self.assertEqual(len(leave_calls), 1)
        self.assertEqual(leave_calls[0][2]["max_retries"], 1)

    async def test_avatar_redirect_is_validated_before_following(self):
        client = FakeClient()
        client.response = FakeResponse(
            302,
            headers={"Location": "https://127.0.0.1/avatar.png"},
        )
        http = self.make_http(client)

        with self.assertRaises(MatrixHTTPError):
            await http.fetch_remote_image("https://1.1.1.1/avatar.png", 1024)

        self.assertEqual(len(client.calls), 1)
        self.assertFalse(client.calls[0][2].get("allow_redirects", True))


if __name__ == "__main__":
    unittest.main()
