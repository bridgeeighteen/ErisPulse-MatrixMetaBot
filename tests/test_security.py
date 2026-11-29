"""Command-layer private-chat boundary tests."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

from MatrixMetaBot.security import (
    MatrixMembershipSource,
    PrivateChatGuard,
    RoomMembers,
    is_accepted_private_chat,
    is_private_membership,
    joined_member_ids_from_chunk,
    member_ids_from_chunk,
)


class PrivateRoomTests(unittest.TestCase):
    def test_membership_extraction_counts_join_and_invite(self):
        chunk = [
            {"state_key": "@alice:example.org", "content": {"membership": "join"}},
            {"state_key": "@bot:example.org", "content": {"membership": "join"}},
            {"state_key": "@left:example.org", "content": {"membership": "leave"}},
            {"state_key": "@invited:example.org", "content": {"membership": "invite"}},
        ]
        self.assertEqual(
            member_ids_from_chunk(chunk),
            {"@alice:example.org", "@bot:example.org", "@invited:example.org"},
        )

    def test_joined_membership_ignores_invites(self):
        chunk = [
            {"state_key": "@alice:example.org", "content": {"membership": "join"}},
            {"state_key": "@bot:example.org", "content": {"membership": "invite"}},
            {"state_key": "@left:example.org", "content": {"membership": "leave"}},
        ]
        self.assertEqual(
            joined_member_ids_from_chunk(chunk),
            {"@alice:example.org"},
        )

    def test_private_room_has_exactly_sender_and_bot(self):
        self.assertTrue(
            is_private_membership(
                {"@alice:example.org", "@bot:example.org"},
                sender="@alice:example.org",
                bot="@bot:example.org",
            )
        )
        self.assertFalse(
            is_private_membership(
                {"@alice:example.org", "@bot:example.org", "@eve:example.org"},
                sender="@alice:example.org",
                bot="@bot:example.org",
            )
        )

    def test_accepted_private_chat_requires_joined_pair_without_pending(self):
        alice = "@alice:example.org"
        bot = "@bot:example.org"
        self.assertTrue(
            is_accepted_private_chat(
                RoomMembers(frozenset({alice, bot}), frozenset()),
                sender=alice,
                bot=bot,
            )
        )
        self.assertFalse(
            is_accepted_private_chat(
                RoomMembers(frozenset({alice}), frozenset({bot})),
                sender=alice,
                bot=bot,
            )
        )
        self.assertFalse(
            is_accepted_private_chat(
                RoomMembers(frozenset({alice, bot}), frozenset({"@eve:example.org"})),
                sender=alice,
                bot=bot,
            )
        )

    def test_membership_requires_distinct_sender_and_bot(self):
        self.assertFalse(
            is_private_membership(
                {"@bot:example.org"},
                sender="@bot:example.org",
                bot="@bot:example.org",
            )
        )


class FakeEvent:
    def __init__(
        self,
        *,
        room_id="!room:example.org",
        sender="@alice:example.org",
        bot="@bot:example.org",
    ):
        self.data = {
            "matrix_room_id": room_id,
            "self": {"user_id": bot},
        }
        self.sender = sender

    def get(self, key, default=None):
        return self.data.get(key, default)

    def get_user_id(self):
        return self.sender

    def get_self_user_id(self):
        return self.data["self"]["user_id"]


class FakeSource:
    def __init__(
        self,
        members=None,
        error=None,
        creator="",
        creator_error=None,
        pending=None,
    ):
        self.room_members = RoomMembers(
            frozenset(members or set()),
            frozenset(pending or set()),
        )
        self.error = error
        self.creator_id = creator
        self.creator_error = creator_error
        self.calls = []
        self.creator_calls = []

    async def members(self, room_id):
        self.calls.append(room_id)
        if self.error is not None:
            raise self.error
        return self.room_members

    async def creator(self, room_id):
        self.creator_calls.append(room_id)
        if self.creator_error is not None:
            raise self.creator_error
        return self.creator_id


class FakeLogger:
    def __init__(self):
        self.warnings = []

    def warning(self, *args, **kwargs):
        self.warnings.append(args)


class PrivateChatGuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_guard_allows_two_member_room(self):
        source = FakeSource({"@alice:example.org", "@bot:example.org"})
        guard = PrivateChatGuard(source, FakeLogger())
        self.assertTrue(await guard.is_private(FakeEvent()))
        self.assertEqual(source.calls, ["!room:example.org"])

    async def test_guard_rejects_third_party(self):
        source = FakeSource(
            {"@alice:example.org", "@bot:example.org", "@eve:example.org"}
        )
        guard = PrivateChatGuard(source, FakeLogger())
        self.assertFalse(await guard.is_private(FakeEvent()))

    async def test_guard_fails_closed_on_source_error(self):
        logger = FakeLogger()
        source = FakeSource(error=RuntimeError("network"))
        guard = PrivateChatGuard(source, logger)
        self.assertFalse(await guard.is_private(FakeEvent()))
        self.assertTrue(logger.warnings)

    async def test_guard_rejects_missing_context(self):
        guard = PrivateChatGuard(FakeSource(), FakeLogger())
        self.assertFalse(await guard.is_private(FakeEvent(room_id="")))
        self.assertFalse(await guard.is_private(object()))

    async def test_invite_grant_requires_sender_created_room(self):
        source = FakeSource(
            {"@alice:example.org", "@bot:example.org"},
            creator="@alice:example.org",
        )
        guard = PrivateChatGuard(source, FakeLogger())
        self.assertTrue(await guard.is_invite_granted(FakeEvent()))

        source.creator_id = "@bot:example.org"
        self.assertFalse(await guard.is_invite_granted(FakeEvent()))

    async def test_invite_grant_rejects_non_private_room(self):
        source = FakeSource(
            {"@alice:example.org", "@bot:example.org", "@eve:example.org"},
            creator="@alice:example.org",
        )
        guard = PrivateChatGuard(source, FakeLogger())
        self.assertFalse(await guard.is_invite_granted(FakeEvent()))
        self.assertEqual(source.creator_calls, [])

    async def test_invite_grant_fails_closed_on_creator_error(self):
        logger = FakeLogger()
        source = FakeSource(
            {"@alice:example.org", "@bot:example.org"},
            creator_error=RuntimeError("network"),
        )
        guard = PrivateChatGuard(source, logger)
        self.assertFalse(await guard.is_invite_granted(FakeEvent()))
        self.assertTrue(logger.warnings)

    async def test_invite_grant_fails_closed_without_creator_source(self):
        class MembersOnly:
            async def members(self, room_id):
                return RoomMembers(
                    frozenset({"@alice:example.org", "@bot:example.org"}),
                    frozenset(),
                )

        guard = PrivateChatGuard(MembersOnly(), FakeLogger())
        self.assertFalse(await guard.is_invite_granted(FakeEvent()))

    async def test_pending_invitee_disqualifies_private_chat(self):
        source = FakeSource(
            {"@alice:example.org", "@bot:example.org"},
            pending={"@eve:example.org"},
            creator="@alice:example.org",
        )
        guard = PrivateChatGuard(source, FakeLogger())
        self.assertFalse(await guard.is_private(FakeEvent()))
        self.assertFalse(await guard.is_invite_granted(FakeEvent()))

    async def test_unaccepted_bot_invite_disqualifies_private_chat(self):
        source = FakeSource(
            {"@alice:example.org"},
            pending={"@bot:example.org"},
            creator="@alice:example.org",
        )
        guard = PrivateChatGuard(source, FakeLogger())
        self.assertFalse(await guard.is_private(FakeEvent()))
        self.assertFalse(await guard.is_invite_granted(FakeEvent()))


class FakeAdapter:
    def __init__(self, chunk=None, creator=""):
        self.chunk = chunk or []
        self.creator = creator
        self.endpoints = []

    async def call_api(self, endpoint, method="GET", account_id=None):
        self.endpoints.append(endpoint)
        if endpoint.endswith("/members"):
            return {"status": "ok", "data": {"chunk": self.chunk}}
        if endpoint.endswith("/state/m.room.create"):
            return {"status": "ok", "data": {"sender": self.creator}}
        raise AssertionError(endpoint)


class MatrixMembershipSourceTests(unittest.IsolatedAsyncioTestCase):
    async def test_members_separates_joined_and_pending(self):
        adapter = FakeAdapter(
            chunk=[
                {"state_key": "@alice:example.org", "content": {"membership": "join"}},
                {"state_key": "@bot:example.org", "content": {"membership": "invite"}},
                {"state_key": "@eve:example.org", "content": {"membership": "knock"}},
            ]
        )
        source = MatrixMembershipSource(lambda: (adapter, "meta", "https://m.example"))
        room = await source.members("!dm:example.org")
        self.assertEqual(room.joined, frozenset({"@alice:example.org"}))
        self.assertEqual(room.pending, frozenset({"@bot:example.org", "@eve:example.org"}))

    async def test_creator_reads_room_create_sender(self):
        adapter = FakeAdapter(creator="@alice:example.org")
        source = MatrixMembershipSource(lambda: (adapter, "meta", "https://m.example"))
        self.assertEqual(await source.creator("!dm:example.org"), "@alice:example.org")
        self.assertTrue(
            adapter.endpoints[-1].endswith("/state/m.room.create"),
        )


class CommandContractTests(unittest.TestCase):
    @staticmethod
    def _core_tree() -> ast.AST:
        core = Path(__file__).resolve().parents[1] / "MatrixMetaBot" / "Core.py"
        return ast.parse(core.read_text(encoding="utf-8"))

    def test_mutating_commands_are_private_only(self):
        tree = self._core_tree()
        expected = {
            "create_command",
            "issue_command",
            "revoke_command",
            "delete_command",
            "rename_command",
            "avatar_command",
            "transfer_command",
        }
        found = set()
        for node in ast.walk(tree):
            if not isinstance(node, ast.AsyncFunctionDef) or node.name not in expected:
                continue
            for decorator in node.decorator_list:
                if (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr == "_guarded"
                ):
                    options = {kw.arg: kw.value for kw in decorator.keywords}
                    private_only = options.get("private_only")
                    self.assertIsInstance(private_only, ast.Constant)
                    self.assertTrue(private_only.value)
                    found.add(node.name)
        self.assertEqual(found, expected)

    def test_create_and_delete_are_not_master_only(self):
        tree = self._core_tree()
        for name in ("create_command", "delete_command"):
            node = next(
                item
                for item in ast.walk(tree)
                if isinstance(item, ast.AsyncFunctionDef) and item.name == name
            )
            options = {}
            for decorator in node.decorator_list:
                if (
                    isinstance(decorator, ast.Call)
                    and isinstance(decorator.func, ast.Attribute)
                    and decorator.func.attr == "_guarded"
                ):
                    options = {kw.arg: kw.value for kw in decorator.keywords}
            self.assertNotIn("master", options)

    def test_create_command_checks_invite_grant(self):
        tree = self._core_tree()
        create = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "create_command"
        )
        calls = [node for node in ast.walk(create) if isinstance(node, ast.Call)]
        self.assertTrue(
            any(
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "is_invite_granted"
                for node in calls
            )
        )
        self.assertTrue(
            any(
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "_requester"
                and any(kw.arg == "invite_granted" for kw in node.keywords)
                for node in calls
            )
        )

    def test_delete_uses_confirmation_policy(self):
        tree = self._core_tree()
        delete = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "delete_command"
        )
        calls = [node for node in ast.walk(delete) if isinstance(node, ast.Call)]
        self.assertTrue(
            any(
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "delete_confirmations"
                for node in calls
            )
        )
        self.assertEqual(
            sum(
                1
                for node in calls
                if isinstance(node.func, ast.Attribute)
                and node.func.attr == "confirm"
            ),
            1,
        )

    def test_create_command_builds_create_request(self):
        tree = self._core_tree()
        create = next(
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef) and node.name == "create_command"
        )
        calls = [node for node in ast.walk(create) if isinstance(node, ast.Call)]
        self.assertTrue(
            any(
                isinstance(node.func, ast.Name)
                and node.func.id == "CreateProjectRequest"
                and any(kw.arg == "leave_auto_join_rooms" for kw in node.keywords)
                for node in calls
            )
        )
        self.assertTrue(
            any(
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "_take_flag"
                and any(
                    isinstance(arg, ast.Constant)
                    and arg.value == "--leave-auto-join-rooms"
                    for arg in node.args
                )
                for node in calls
            )
        )


if __name__ == "__main__":
    unittest.main()
