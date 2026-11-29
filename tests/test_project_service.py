"""ProjectService authorization tests."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from MatrixMetaBot.CreateProjectFlow import CreateProjectRequest
from MatrixMetaBot.models import ProvisionError, Requester
from MatrixMetaBot.ProjectService import ProjectService


class FakeCreateFlow:
    def __init__(self):
        self.calls: list[tuple] = []

    async def create(self, request, target, *, actor=""):
        self.calls.append((request, target, actor))
        record = SimpleNamespace(project=request.project, creator=request.creator)
        return SimpleNamespace(record=record, code="mbc_code", warnings=())


class FakeProvisioner:
    def __init__(self):
        self.records: dict[str, object] = {}
        self.calls: list[tuple] = []
        self.create_flow = FakeCreateFlow()

    async def get_project(self, project):
        return self.records.get(project)

    async def list_projects(self, user_id, is_admin):
        self.calls.append(("list_projects", user_id, is_admin))
        items = list(self.records.values())
        if is_admin:
            return items
        return [item for item in items if item.creator == user_id]

    async def create(
        self,
        project,
        display_name,
        creator,
        actor,
        avatar="",
        leave_auto_join_rooms=False,
    ):
        self.calls.append(
            (
                "create",
                project,
                display_name,
                creator,
                actor,
                avatar,
                leave_auto_join_rooms,
            )
        )
        record = SimpleNamespace(project=project, creator=creator)
        self.records[project] = record
        return record, "mbc_code"

    async def issue(self, project, actor):
        self.calls.append(("issue", project, actor))
        return self.records[project], "mbc_code"

    async def revoke(self, project, actor):
        self.calls.append(("revoke", project, actor))
        return self.records[project]

    async def delete(self, project, actor):
        self.calls.append(("delete", project, actor))
        return self.records[project]

    async def rename(self, project, name, actor):
        self.calls.append(("rename", project, name, actor))
        return self.records[project], True, ""

    async def set_avatar(self, project, source, actor):
        self.calls.append(("set_avatar", project, source, actor))
        return self.records[project], True, ""

    async def transfer(self, project, creator, actor):
        self.calls.append(("transfer", project, creator, actor))
        record = self.records[project]
        record.creator = creator
        return record

    async def audit_entries(self, limit=20):
        self.calls.append(("audit_entries", limit))
        return [{"action": "test"}]

    async def claim(self, code):
        self.calls.append(("claim", code))
        return {"ok": True}

    async def cleanup_expired(self):
        self.calls.append(("cleanup_expired",))
        return 2


def make_service():
    provisioner = FakeProvisioner()
    provisioner.records["weather"] = SimpleNamespace(
        project="weather", creator="@alice:example.org"
    )
    provisioner.records["news"] = SimpleNamespace(
        project="news", creator="@bob:example.org"
    )
    return ProjectService(provisioner, provisioner.create_flow), provisioner


ALICE = Requester("@alice:example.org", False)
INVITED_ALICE = Requester(
    "@alice:example.org",
    False,
    invite_granted=True,
)
BOB = Requester("@bob:example.org", False)
ADMIN = Requester("@admin:example.org", True)


class ProjectServiceTests(unittest.IsolatedAsyncioTestCase):
    async def test_owner_can_manage_own_project(self):
        service, provisioner = make_service()

        record = await service.get_project(ALICE, "weather")
        self.assertEqual(record.project, "weather")

        await service.issue(ALICE, "weather")
        await service.revoke(ALICE, "weather")
        await service.rename(ALICE, "weather", "Weather")
        await service.set_avatar(ALICE, "weather", "mxc://example.org/avatar")

        self.assertIn(("issue", "weather", "@alice:example.org"), provisioner.calls)
        self.assertIn(("revoke", "weather", "@alice:example.org"), provisioner.calls)
        self.assertIn(
            ("rename", "weather", "Weather", "@alice:example.org"),
            provisioner.calls,
        )
        self.assertIn(
            ("set_avatar", "weather", "mxc://example.org/avatar", "@alice:example.org"),
            provisioner.calls,
        )

    async def test_non_owner_gets_not_found(self):
        service, provisioner = make_service()

        with self.assertRaises(ProvisionError) as ctx:
            await service.get_project(BOB, "weather")
        self.assertEqual(ctx.exception.code, "project_not_found")

        with self.assertRaises(ProvisionError) as ctx:
            await service.issue(BOB, "weather")
        self.assertEqual(ctx.exception.code, "project_not_found")
        self.assertFalse(any(call[0] == "issue" for call in provisioner.calls))

    async def test_create_passes_auto_join_choice(self):
        service, provisioner = make_service()

        await service.create(
            ADMIN,
            CreateProjectRequest(
                project="new",
                display_name="New",
                creator="@alice:example.org",
                leave_auto_join_rooms=True,
            ),
            SimpleNamespace(user_id="@admin:example.org"),
        )

        request, target, actor = provisioner.create_flow.calls[0]
        self.assertTrue(request.leave_auto_join_rooms)
        self.assertEqual(target.user_id, "@admin:example.org")
        self.assertEqual(actor, "@admin:example.org")

    async def test_admin_can_manage_any_project(self):
        service, provisioner = make_service()

        await service.get_project(ADMIN, "news")
        await service.issue(ADMIN, "news")
        self.assertIn(("issue", "news", "@admin:example.org"), provisioner.calls)

    async def test_invited_non_admin_can_create_own_project(self):
        service, provisioner = make_service()

        await service.create(
            INVITED_ALICE,
            CreateProjectRequest("new", "New", "@alice:example.org"),
            SimpleNamespace(user_id="@alice:example.org"),
        )

        request, target, actor = provisioner.create_flow.calls[0]
        self.assertEqual(request.creator, "@alice:example.org")
        self.assertEqual(target.user_id, "@alice:example.org")
        self.assertEqual(actor, "@alice:example.org")

    async def test_non_admin_create_requires_invite_grant(self):
        service, provisioner = make_service()

        with self.assertRaises(ProvisionError) as ctx:
            await service.create(
                ALICE,
                CreateProjectRequest("new", "New", "@alice:example.org"),
                SimpleNamespace(user_id="@alice:example.org"),
            )
        self.assertEqual(ctx.exception.code, "invite_required")
        self.assertEqual(provisioner.create_flow.calls, [])

    async def test_non_admin_cannot_create_for_another_owner(self):
        service, provisioner = make_service()

        with self.assertRaises(ProvisionError) as ctx:
            await service.create(
                INVITED_ALICE,
                CreateProjectRequest("new", "New", "@bob:example.org"),
                SimpleNamespace(user_id="@alice:example.org"),
            )
        self.assertEqual(ctx.exception.code, "owner_flag_admin_only")
        self.assertEqual(provisioner.create_flow.calls, [])

    async def test_admin_can_create_for_another_owner_without_invite(self):
        service, provisioner = make_service()

        await service.create(
            ADMIN,
            CreateProjectRequest("new", "New", "@bob:example.org"),
            SimpleNamespace(user_id="@admin:example.org"),
        )

        request, target, actor = provisioner.create_flow.calls[0]
        self.assertEqual(request.creator, "@bob:example.org")
        self.assertEqual(actor, "@admin:example.org")

    async def test_owner_can_delete_own_project(self):
        service, provisioner = make_service()

        await service.delete(ALICE, "weather")

        self.assertIn(("delete", "weather", "@alice:example.org"), provisioner.calls)

    async def test_admin_can_delete_any_project(self):
        service, provisioner = make_service()

        await service.delete(ADMIN, "weather")

        self.assertIn(("delete", "weather", "@admin:example.org"), provisioner.calls)

    async def test_non_owner_cannot_delete(self):
        service, provisioner = make_service()

        with self.assertRaises(ProvisionError) as ctx:
            await service.delete(BOB, "weather")
        self.assertEqual(ctx.exception.code, "project_not_found")
        self.assertFalse(any(call[0] == "delete" for call in provisioner.calls))

    def test_delete_confirmation_count(self):
        service, _ = make_service()
        weather = SimpleNamespace(creator="@alice:example.org")
        news = SimpleNamespace(creator="@bob:example.org")

        self.assertEqual(ProjectService.delete_confirmations(ALICE, weather), 1)
        self.assertEqual(ProjectService.delete_confirmations(ADMIN, news), 2)
        self.assertEqual(
            ProjectService.delete_confirmations(
                ADMIN,
                SimpleNamespace(creator="@admin:example.org"),
            ),
            1,
        )

    async def test_admin_required_for_remaining_privileged_operations(self):
        service, provisioner = make_service()

        operations = [
            lambda: service.transfer(ALICE, "weather", "@bob:example.org"),
            lambda: service.audit_entries(ALICE),
        ]
        for operation in operations:
            with self.assertRaises(ProvisionError) as ctx:
                await operation()
            self.assertEqual(ctx.exception.code, "admin_required")

        self.assertFalse(
            any(
                call[0] in ("transfer", "audit_entries")
                for call in provisioner.calls
            )
        )

    async def test_list_filters_for_non_admin_and_admin(self):
        service, provisioner = make_service()

        alice = await service.list_projects(ALICE)
        bob = await service.list_projects(BOB)
        admin = await service.list_projects(ADMIN)

        self.assertEqual([item.project for item in alice], ["weather"])
        self.assertEqual([item.project for item in bob], ["news"])
        self.assertEqual({item.project for item in admin}, {"weather", "news"})
        self.assertIn(("list_projects", "@alice:example.org", False), provisioner.calls)
        self.assertIn(("list_projects", "@admin:example.org", True), provisioner.calls)

    async def test_https_avatar_is_admin_only(self):
        service, provisioner = make_service()

        with self.assertRaises(ProvisionError) as ctx:
            await service.set_avatar(ALICE, "weather", "https://example.org/a.png")
        self.assertEqual(ctx.exception.code, "avatar_url_admin_only")

        with self.assertRaises(ProvisionError) as ctx:
            await service.set_avatar(ALICE, "weather", "  https://example.org/a.png")
        self.assertEqual(ctx.exception.code, "avatar_url_admin_only")
        self.assertFalse(any(call[0] == "set_avatar" for call in provisioner.calls))

        await service.set_avatar(ALICE, "weather", "mxc://example.org/a")
        await service.set_avatar(ADMIN, "weather", "https://example.org/a.png")
        self.assertEqual(
            sum(1 for call in provisioner.calls if call[0] == "set_avatar"),
            2,
        )

    async def test_claim_and_cleanup_do_not_require_requester(self):
        service, provisioner = make_service()

        self.assertEqual(await service.claim("mbc_code"), {"ok": True})
        self.assertEqual(await service.cleanup_expired(), 2)
        self.assertIn(("claim", "mbc_code"), provisioner.calls)
        self.assertIn(("cleanup_expired",), provisioner.calls)


if __name__ == "__main__":
    unittest.main()
