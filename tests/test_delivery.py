"""ClaimDelivery tests with a fake MatrixAdapter and a narrow delivery store."""

from __future__ import annotations

import unittest

from MatrixMetaBot.ClaimDelivery import ClaimDelivery, ClaimTarget
from MatrixMetaBot.config import MatrixMetaBotConfig
from MatrixMetaBot.models import ProjectRecord, ProvisionError
from MatrixMetaBot.ProvisioningPolicy import ProvisioningPolicy


class FakeStore:
    """只实现 ClaimDelivery 需要的四个方法，不暴露 Provisioner。"""

    def __init__(self):
        self.rooms: dict[str, dict] = {}
        self.audit: list[dict] = []

    async def get_room(self, creator):
        return self.rooms.get(creator, {})

    async def save_room(self, creator, room):
        self.rooms[creator] = room

    async def delete_room(self, creator):
        self.rooms.pop(creator, None)

    async def append_audit(self, entry):
        self.audit.append(entry)


class FakeSend:
    def __init__(self, adapter, kind, target):
        self.adapter = adapter
        self.kind = kind
        self.target = target
        self.account = ""

    def Using(self, account):
        self.account = account
        return self

    async def Notice(self, text):
        ok = not (self.adapter.fail_user and self.kind == "user")
        self.adapter.sent.append((self.kind, self.target, self.account, text))
        return {"status": "ok" if ok else "failed"}


class FakeSendFactory:
    def __init__(self, adapter):
        self.adapter = adapter

    def To(self, kind, target):
        return FakeSend(self.adapter, kind, target)


class FakeAdapter:
    def __init__(self, fail_user=False):
        self.sent = []
        self.created_rooms = []
        self.fail_user = fail_user
        self.Send = FakeSendFactory(self)

    async def call_api(self, path, **kwargs):
        self.created_rooms.append((path, kwargs))
        return {
            "status": "ok",
            "data": {"room_id": "!control:example.org"},
        }


class FakeLogger:
    def warning(self, *args, **kwargs):
        return None

    def error(self, *args, **kwargs):
        return None


class FakeEvent:
    def __init__(self, user_id, detail_type="private", reply_result=None):
        self.user_id = user_id
        self.detail_type = detail_type
        self.reply_result = reply_result or {"status": "ok"}
        self.replies = []

    def get_user_id(self):
        return self.user_id

    def get_detail_type(self):
        return self.detail_type

    def get_self_account_id(self):
        return "meta"

    async def reply(self, text, method=None):
        self.replies.append((text, method))
        return self.reply_result


def target_for(event, *, is_private):
    return ClaimTarget.from_event(
        event,
        is_private=is_private,
        account_id="meta",
    )


def make_record(creator="@alice:example.org"):
    return ProjectRecord(
        project="weather",
        backend="synapse",
        server_name="example.org",
        user_id="@weather_bot:example.org",
        localpart="weather_bot",
        backend_user_ref="ref-1",
        creator=creator,
        display_name="Weather",
        created_by="@admin:example.org",
        created_at=0,
        device_id="META-0123456789ABCDEF",
    )


def make_delivery(
    adapter,
    cfg=None,
    *,
    store=None,
    router_base_url="",
):
    cfg = cfg or MatrixMetaBotConfig(public_base_url="https://bot.example.org")
    store = store or FakeStore()
    policy = ProvisioningPolicy.from_config(cfg)
    delivery = ClaimDelivery(
        policy_getter=lambda: policy,
        matrix_context_getter=lambda: (
            adapter,
            "meta",
            "https://matrix.example.org",
        ),
        store_getter=lambda: store,
        router_base_url_getter=lambda: router_base_url,
        logger=FakeLogger(),
        translate=lambda key, **kwargs: kwargs.get("link", key),
        namespace="MatrixMetaBot",
    )
    return delivery, store


class ClaimDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_delivery_replies_in_room_and_audits(self):
        adapter = FakeAdapter()
        delivery, store = make_delivery(adapter)
        event = FakeEvent("@alice:example.org")
        await delivery.deliver(
            target_for(event, is_private=True), make_record(), "mbc_test"
        )

        self.assertEqual(len(event.replies), 1)
        self.assertIn("/MatrixMetaBot/claim#code=mbc_test", event.replies[0][0])
        self.assertEqual(event.replies[0][1], "Notice")
        self.assertEqual(adapter.sent, [])
        self.assertEqual(len(store.audit), 1)

    async def test_group_event_falls_back_to_direct_message(self):
        adapter = FakeAdapter()
        delivery, store = make_delivery(adapter)
        event = FakeEvent("@alice:example.org", detail_type="group")
        await delivery.deliver(
            target_for(event, is_private=False), make_record(), "mbc_test"
        )

        self.assertEqual(len(adapter.sent), 1)
        self.assertEqual(adapter.sent[0][0], "user")
        self.assertEqual(adapter.sent[0][1], "@alice:example.org")
        self.assertEqual(adapter.sent[0][2], "meta")
        self.assertEqual(len(store.audit), 1)

    async def test_control_room_is_created_when_direct_message_fails(self):
        adapter = FakeAdapter(fail_user=True)
        delivery, store = make_delivery(adapter)
        event = FakeEvent("@alice:example.org", detail_type="group")
        await delivery.deliver(
            target_for(event, is_private=False), make_record(), "mbc_test"
        )

        self.assertEqual(len(adapter.created_rooms), 1)
        path, create_kwargs = adapter.created_rooms[0]
        self.assertEqual(path, "/_matrix/client/v3/createRoom")
        self.assertEqual(
            create_kwargs["initial_state"],
            [
                {
                    "type": "m.room.history_visibility",
                    "state_key": "",
                    "content": {"history_visibility": "invited"},
                }
            ],
        )
        self.assertEqual(
            store.rooms["@alice:example.org"]["room_id"],
            "!control:example.org",
        )
        self.assertEqual(adapter.sent[-1][0], "group")
        self.assertEqual(adapter.sent[-1][1], "!control:example.org")
        self.assertEqual(len(store.audit), 1)

    async def test_link_requires_https_unless_localhost_allowed(self):
        delivery, _ = make_delivery(
            FakeAdapter(),
            MatrixMetaBotConfig(public_base_url="http://bot.example.org"),
        )
        with self.assertRaises(ProvisionError):
            delivery.link_for("mbc_test")

        local, _ = make_delivery(
            FakeAdapter(),
            MatrixMetaBotConfig(
                public_base_url="http://localhost:8000",
                allow_insecure_http=True,
            ),
        )
        self.assertEqual(
            local.link_for("mbc_test"),
            "http://localhost:8000/MatrixMetaBot/claim#code=mbc_test",
        )

    async def test_router_base_url_is_used_when_config_is_empty(self):
        delivery, _ = make_delivery(
            FakeAdapter(),
            MatrixMetaBotConfig(),
            router_base_url="https://router.example.org",
        )
        self.assertEqual(
            delivery.link_for("mbc_test"),
            "https://router.example.org/MatrixMetaBot/claim#code=mbc_test",
        )


if __name__ == "__main__":
    unittest.main()
