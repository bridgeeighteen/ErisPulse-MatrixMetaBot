"""DirectRoom policy and gateway tests."""

from __future__ import annotations

import unittest

from MatrixMetaBot.DirectRoom import DirectRoom, direct_room_body
from MatrixMetaBot.models import ProvisionError


class FakeGateway:
    def __init__(self):
        self.created = []
        self.sent = []
        self.user_sent = []
        self.fail_send = False

    async def create_room(self, body):
        self.created.append(body)
        return "!dm:example.org"

    async def send_room(self, room_id, text):
        self.sent.append((room_id, text))
        return not self.fail_send

    async def send_user(self, user_id, text):
        self.user_sent.append((user_id, text))
        return False


class DirectRoomTests(unittest.IsolatedAsyncioTestCase):
    def test_body_contains_shared_private_room_policy(self):
        body = direct_room_body("@alice:example.org", "Weather", "topic")
        self.assertEqual(body["invite"], ["@alice:example.org"])
        self.assertTrue(body["is_direct"])
        self.assertEqual(body["preset"], "trusted_private_chat")
        self.assertEqual(
            body["initial_state"][0]["content"]["history_visibility"],
            "invited",
        )

    async def test_create_and_send_uses_one_policy(self):
        gateway = FakeGateway()
        room = DirectRoom(gateway)

        room_id = await room.create_and_send(
            "@alice:example.org",
            "Welcome!",
            name="Weather",
        )

        self.assertEqual(room_id, "!dm:example.org")
        self.assertEqual(gateway.created[0]["name"], "Weather")
        self.assertEqual(gateway.sent, [("!dm:example.org", "Welcome!")])

    async def test_send_failure_raises_delivery_error(self):
        gateway = FakeGateway()
        gateway.fail_send = True
        room = DirectRoom(gateway)

        with self.assertRaises(ProvisionError) as ctx:
            await room.create_and_send("@alice:example.org", "Welcome!")

        self.assertEqual(ctx.exception.code, "delivery_failed")


if __name__ == "__main__":
    unittest.main()
