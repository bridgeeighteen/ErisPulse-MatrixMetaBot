"""MatrixMetaBot 的 ErisPulse 适配层：命令注册、路由、权限与 Runtime。"""

from __future__ import annotations

import time
from datetime import datetime
from functools import wraps
from typing import Any, Optional

from ErisPulse.Core.Bases import BaseModule, ModuleMeta
from ErisPulse.Core.Event import Event, command
from ErisPulse.loaders import ModuleLoadStrategy

from . import __version__
from .ClaimDelivery import ClaimDelivery, ClaimTarget
from .config import MatrixMetaBotConfig
from .CreateProjectFlow import CreateProjectRequest
from .errors import public_message
from .i18n import Messages
from .models import (
    ProjectRecord,
    ProvisionError,
    Requester,
)
from .ProjectService import ProjectService
from .Runtime import Runtime

MODULE_NAME = "MatrixMetaBot"
VERSION = __version__


class Main(BaseModule):
    """Matrix 元机器人：集中创建项目 Bot 并一次性交付个人 Token。"""

    ConfigClass = MatrixMetaBotConfig
    I18nClass = Messages

    def __init__(self, sdk=None):
        from ErisPulse import sdk as _sdk

        self.sdk = sdk or _sdk
        self.logger = self.sdk.logger.get_child(MODULE_NAME)
        self._runtime: Optional[Runtime] = None

    @staticmethod
    def get_load_strategy():
        return ModuleLoadStrategy(
            lazy_load=False,
            priority=60,
        )

    @staticmethod
    def get_meta():
        meta = {
            "name": "MatrixMetaBot",
            "description": "Matrix 元机器人：集中创建项目 Bot，并一次性安全交付个人 Token。",
            "version": VERSION,
            "author": "ErisPulse Community",
            "homepage": "https://github.com/ErisPulse/ErisPulse-MatrixMetaBot",
            "group": "管理",
            "tags": ["matrix", "botfather", "provisioning", "synapse", "mas"],
            "min_sdk_version": "2.10.0",
        }
        try:
            return ModuleMeta(**meta)
        except Exception:
            return meta

    # ------------------------------------------------------------ 生命周期
    def _cfg(self) -> Any:
        try:
            return self.cfg
        except Exception:
            return MatrixMetaBotConfig()

    def _t(self, key: str, **kwargs: Any) -> str:
        try:
            from ErisPulse import i18n

            full = f"{self._namespace()}.{key}"
            return i18n.t(full, default=key, **kwargs)
        except Exception:
            return key

    async def on_load(self, event: dict):
        self._runtime = Runtime(
            sdk=self.sdk,
            logger=self.logger,
            config_getter=self._cfg,
            module_name=self._namespace(),
            translate=self._t,
        )
        self._runtime.start()
        self._register_commands()
        self._register_routes()
        self._register_dashboard_view()
        self.spawn(self._prepare_mas_client())
        self.spawn(self._runtime.cleanup_loop())
        policy = self._runtime.policy
        self.logger.info(
            "MatrixMetaBot 已加载（backend=%s, claim=%s）",
            policy.backend,
            "configured" if policy.public_base_url else "missing",
        )
        if policy.backend == "auto" and not policy.mas_configured:
            self.logger.info("MAS 未配置，auto 将使用 Synapse 后端")
        if (
            policy.backend != "synapse"
            and policy.mas_configured
            and policy.mas.dynamic_client
            and not policy.mas_static_client
        ):
            self.logger.info(
                "MAS 动态 OAuth 客户端已启用；首次注册后需把 client_id "
                "加入 policy.data.admin_clients"
            )
        if not policy.public_base_url:
            self.logger.warning(
                "MatrixMetaBot.public_base_url 未配置；将尝试使用 Router base_url，"
                "生产环境建议显式配置公开 HTTPS 地址"
            )
        try:
            adapter, account_name, _ = self._runtime.matrix_context()
            accounts = dict(adapter.enabled_accounts or {})
            account = accounts.get(account_name)
            if account is not None and not bool(
                getattr(account, "auto_accept_invites", True)
            ):
                self.logger.warning(
                    "MatrixAdapter 账户 %s 关闭了 auto_accept_invites；"
                    "元机器人不会接受私聊邀请，用户将无法获得创建权限",
                    account_name,
                )
        except Exception:
            pass

    async def _prepare_mas_client(self) -> None:
        """启动时确保 MAS 动态客户端已注册，并把非敏感 client_id 打到终端。"""
        try:
            info = await self._runtime_required.mas_client_status(register=True)
        except Exception as exc:
            self.logger.warning("准备 MAS OAuth 客户端失败: %s", exc)
            return
        mode = str(info.get("mode") or "none")
        client_id = str(info.get("client_id") or "")
        if mode == "dynamic":
            if client_id:
                self.logger.info(
                    "MAS 动态 OAuth 客户端 client_id=%s；"
                    "请将该 ID 加入 MAS 配置文件的 policy.data.admin_clients 变量",
                    client_id,
                )
            else:
                self.logger.warning("MAS 动态 OAuth 客户端尚未注册")
        elif mode == "static" and client_id:
            self.logger.info("MAS 静态 OAuth 客户端 client_id=%s", client_id)

    async def on_unload(self, event: dict):
        self._unregister_dashboard_view()
        if self._runtime is not None:
            await self._runtime.close()
        self.logger.info("MatrixMetaBot 已卸载")

    def on_config_update(self, old_config, new_config):
        if self._runtime is not None:
            self._runtime.refresh()
            try:
                self.spawn(self._prepare_mas_client())
            except Exception:
                pass
        self.logger.info("MatrixMetaBot 配置已更新，后端/加密缓存已重置")

    # ------------------------------------------------------------ 依赖装配
    def _namespace(self) -> str:
        return getattr(self, "_module_name", None) or MODULE_NAME

    @property
    def _runtime_required(self) -> Runtime:
        if self._runtime is None:
            raise ProvisionError("module not loaded", code="module_not_loaded")
        return self._runtime

    @property
    def _project_service(self) -> ProjectService:
        projects = self._runtime_required.projects
        if projects is None:
            raise ProvisionError("module not loaded", code="module_not_loaded")
        return projects

    @property
    def _claim_delivery(self) -> ClaimDelivery:
        delivery = self._runtime_required.delivery
        if delivery is None:
            raise ProvisionError("module not loaded", code="module_not_loaded")
        return delivery

    def _claim_target(self, event: Event) -> ClaimTarget:
        _, account_name, _ = self._runtime_required.matrix_context()
        return ClaimTarget.from_event(
            event,
            is_private=True,
            account_id=account_name,
        )

    # ------------------------------------------------------------ 权限 / 回复
    def _is_admin(self, event: Event) -> bool:
        try:
            from ErisPulse.Core import master

            return bool(master.is_master(event))
        except Exception:
            return False

    def _requester(self, event: Event, *, invite_granted: bool = False) -> Requester:
        return Requester(
            event.get_user_id(),
            self._is_admin(event),
            invite_granted,
        )

    async def _reply(self, event: Event, text: str) -> None:
        try:
            await event.reply(text, method="Notice")
        except Exception:
            try:
                await event.reply(text)
            except Exception:
                pass

    async def _fail(self, event: Event, exc: Exception, context: str) -> None:
        self.logger.error(f"{context} 失败: {exc}", exc_info=True)
        await self._reply(event, public_message(exc, self._t))

    def _only_matrix(self, event: Event) -> bool:
        return event.get_platform() == "matrix"

    # ------------------------------------------------------------ 命令边界
    def _guarded(
        self,
        names: list[str],
        *,
        master: bool = False,
        private_only: bool = False,
        cooldown: Optional[str] = None,
        help: str = "",
        usage: str = "",
    ):
        """统一处理平台检查、私聊限制、模块加载检查和异常回复。"""

        def decorator(handler):
            options: dict[str, Any] = {"group": MODULE_NAME, "help": help}
            if master:
                options["master"] = True
            if cooldown:
                options["cooldown"] = cooldown
            if usage:
                options["usage"] = usage

            @command(names, **options)
            @wraps(handler)
            async def wrapped(event: Event):
                if not self._only_matrix(event):
                    await self._reply(event, self._t("only_matrix"))
                    return
                if self._runtime is None:
                    await self._reply(event, self._t("module_not_loaded"))
                    return
                if private_only and not await self._runtime.guard.is_private(event):
                    await self._reply(event, self._t("private_only"))
                    return
                try:
                    await handler(event)
                except Exception as exc:
                    await self._fail(event, exc, names[0])

            return wrapped

        return decorator

    # ------------------------------------------------------------ 命令注册
    def _register_commands(self):
        help_text = self._t("help")

        @command(["metabot", "mb"], help=help_text, group=MODULE_NAME)
        async def metabot_command(event: Event):
            if not self._only_matrix(event):
                await self._reply(event, self._t("only_matrix"))
                return
            await self._reply(event, help_text)

        @self._guarded(
            ["metabot create", "mb create"],
            private_only=True,
            help="创建项目 Bot 并发送一次性领取链接",
            usage=(
                "/metabot create <项目> [显示名] [--owner MXID] [--avatar MXC|URL] "
                "[--leave-auto-join-rooms]"
            ),
        )
        async def create_command(event: Event):
            args = list(event.get_command_args())
            if not args:
                raise ProvisionError(
                    "missing project",
                    code="invalid_project",
                )
            project = args.pop(0)
            owner = self._pop_flag(args, "--owner")
            avatar = self._pop_flag(args, "--avatar")
            leave_auto_join_rooms = self._take_flag(
                args, "--leave-auto-join-rooms"
            )
            display_name = " ".join(args).strip()
            creator = owner or event.get_user_id()
            invite_granted = await self._runtime_required.guard.is_invite_granted(
                event
            )
            result = await self._project_service.create(
                self._requester(event, invite_granted=invite_granted),
                CreateProjectRequest(
                    project=project,
                    display_name=display_name,
                    creator=creator,
                    avatar=avatar,
                    leave_auto_join_rooms=leave_auto_join_rooms,
                ),
                self._claim_target(event),
            )
            record = result.record
            message = self._t(
                "created",
                project=record.project,
                user_id=record.user_id,
                creator=record.creator,
            )
            if "profile_pending" in result.warnings:
                message += f"\n⚠ {self._t('profile_pending')}"
            if "greeting_failed" in result.warnings:
                message += f"\n⚠ {self._t('greeting_pending')}"
            await self._reply(event, message)

        @self._guarded(
            ["metabot list", "mb list"],
            cooldown="2s",
            help="列出自己可管理的项目（管理员看到全部）",
        )
        async def list_command(event: Event):
            requester = self._requester(event)
            items = await self._project_service.list_projects(requester)
            if not items:
                await self._reply(event, self._t("list_empty"))
                return
            lines = [self._t("list_header")]
            for item in items[:50]:
                suffix = f" owner={item.creator}" if requester.is_admin else ""
                lines.append(f"- {item.project} → {item.user_id} [{item.status}]{suffix}")
            if len(items) > 50:
                lines.append(f"... {len(items) - 50} more")
            await self._reply(event, "\n".join(lines))

        @self._guarded(
            ["metabot info", "mb info"],
            cooldown="2s",
            help="查看项目状态",
            usage="/metabot info <项目>",
        )
        async def info_command(event: Event):
            args = list(event.get_command_args())
            if not args:
                raise ProvisionError("missing project", code="invalid_project")
            record = await self._project_service.get_project(
                self._requester(event),
                args[0],
            )
            await self._reply(event, self._format_info(record))

        @self._guarded(
            ["metabot issue", "mb issue"],
            private_only=True,
            help="轮换项目 Token 并发送新的领取链接",
            usage="/metabot issue <项目>",
        )
        async def issue_command(event: Event):
            self._claim_delivery.public_base_url()
            args = list(event.get_command_args())
            if not args:
                raise ProvisionError("missing project", code="invalid_project")
            record, code = await self._project_service.issue(
                self._requester(event),
                args[0],
            )
            await self._claim_delivery.deliver(
                self._claim_target(event), record, code
            )
            message = self._t("issued", project=record.project, creator=record.creator)
            if record.last_error:
                message += f"\n⚠ {self._t('profile_pending')}"
            await self._reply(event, message)

        @self._guarded(
            ["metabot revoke", "mb revoke"],
            private_only=True,
            help="吊销项目当前 Token",
            usage="/metabot revoke <项目>",
        )
        async def revoke_command(event: Event):
            args = list(event.get_command_args())
            if not args:
                raise ProvisionError("missing project", code="invalid_project")
            requester = self._requester(event)
            record = await self._project_service.get_project(requester, args[0])
            confirmed = await event.confirm(
                self._t("revoke_confirm", project=record.project)
            )
            if not confirmed:
                await self._reply(event, self._t("cancelled"))
                return
            record = await self._project_service.revoke(requester, record.project)
            await self._reply(event, self._t("revoked", project=record.project))

        @self._guarded(
            ["metabot delete", "mb delete"],
            private_only=True,
            help="停用项目 Bot 并删除项目记录",
            usage="/metabot delete <项目>",
        )
        async def delete_command(event: Event):
            args = list(event.get_command_args())
            if not args:
                raise ProvisionError("missing project", code="invalid_project")
            requester = self._requester(event)
            record = await self._project_service.get_project(requester, args[0])
            if (
                self._project_service.delete_confirmations(requester, record)
                > 1
            ):
                prompts = [
                    self._t(
                        "delete_confirm_admin",
                        project=record.project,
                        user_id=record.user_id,
                        creator=record.creator,
                    ),
                    self._t(
                        "delete_confirm_second",
                        project=record.project,
                        user_id=record.user_id,
                    ),
                ]
            else:
                prompts = [
                    self._t(
                        "delete_confirm",
                        project=record.project,
                        user_id=record.user_id,
                    )
                ]
            for prompt in prompts:
                if not await event.confirm(prompt):
                    await self._reply(event, self._t("cancelled"))
                    return
            record = await self._project_service.delete(requester, record.project)
            await self._reply(event, self._t("deleted", project=record.project))

        @self._guarded(
            ["metabot rename", "mb rename"],
            private_only=True,
            help="修改项目 Bot 昵称",
            usage="/metabot rename <项目> <显示名>",
        )
        async def rename_command(event: Event):
            args = list(event.get_command_args())
            if len(args) < 2:
                raise ProvisionError(
                    "missing project or name",
                    code="usage_rename",
                )
            project = args.pop(0)
            name = " ".join(args).strip()
            record, applied, _error = await self._project_service.rename(
                self._requester(event),
                project,
                name,
            )
            if applied:
                await self._reply(event, self._t("rename_ok", project=record.project, name=name))
            else:
                await self._reply(event, self._t("profile_pending"))

        @self._guarded(
            ["metabot avatar", "mb avatar"],
            private_only=True,
            help="修改项目 Bot 头像（MXC 或 HTTPS URL）",
            usage="/metabot avatar <项目> <MXC|URL>",
        )
        async def avatar_command(event: Event):
            args = list(event.get_command_args())
            if len(args) < 2:
                raise ProvisionError(
                    "missing project or avatar",
                    code="usage_avatar",
                )
            project = args.pop(0)
            source = args[0]
            record, applied, _error = await self._project_service.set_avatar(
                self._requester(event),
                project,
                source,
            )
            if applied:
                await self._reply(event, self._t("avatar_ok", project=record.project))
            else:
                await self._reply(event, self._t("profile_pending"))

        @self._guarded(
            ["metabot transfer", "mb transfer"],
            master=True,
            private_only=True,
            help="转移项目归属",
            usage="/metabot transfer <项目> <MXID>",
        )
        async def transfer_command(event: Event):
            args = list(event.get_command_args())
            if len(args) < 2:
                raise ProvisionError(
                    "missing project or owner",
                    code="usage_transfer",
                )
            requester = self._requester(event)
            record = await self._project_service.get_project(requester, args[0])
            confirmed = await event.confirm(
                self._t(
                    "transfer_confirm",
                    project=record.project,
                    creator=args[1],
                )
            )
            if not confirmed:
                await self._reply(event, self._t("cancelled"))
                return
            record = await self._project_service.transfer(
                requester,
                record.project,
                args[1],
            )
            await self._reply(
                event,
                self._t("transfer_ok", project=record.project, creator=record.creator),
            )

        @self._guarded(
            ["metabot audit", "mb audit"],
            master=True,
            help="查看最近审计记录",
            usage="/metabot audit [条数]",
        )
        async def audit_command(event: Event):
            args = list(event.get_command_args())
            limit = 20
            if args:
                try:
                    limit = max(1, min(50, int(args[0])))
                except ValueError:
                    pass
            entries = await self._project_service.audit_entries(
                self._requester(event),
                limit,
            )
            if not entries:
                await self._reply(event, self._t("audit_empty"))
                return
            lines = [self._t("audit_header")]
            for item in reversed(entries):
                ts = self._format_time(item.get("ts"))
                lines.append(
                    f"{ts} {item.get('action', '')} {item.get('project', '')} "
                    f"{item.get('result', '')} {item.get('actor', '')}"
                )
                if item.get("detail"):
                    lines.append(f"  {str(item['detail'])[:160]}")
            await self._reply(event, "\n".join(lines))

    @staticmethod
    def _pop_flag(args: list[str], flag: str) -> str:
        if flag not in args:
            return ""
        index = args.index(flag)
        if index + 1 >= len(args):
            raise ProvisionError(
                f"{flag} requires a value",
                code="missing_flag_value",
                params={"flag": flag},
            )
        value = args[index + 1]
        del args[index : index + 2]
        return value

    @staticmethod
    def _take_flag(args: list[str], flag: str) -> bool:
        if flag not in args:
            return False
        while flag in args:
            args.remove(flag)
        return True

    # ------------------------------------------------------------ HTTP 路由
    async def _api_mas_client(self, request):
        query = getattr(request, "query_params", None)
        if query is None:
            query = getattr(request, "query", None) or {}
        register = str(query.get("register", "")).lower() in (
            "1",
            "true",
            "yes",
            "on",
        )
        try:
            info = await self._runtime_required.mas_client_status(register=register)
        except Exception as exc:
            self.logger.warning("读取 MAS OAuth 客户端状态失败: %s", exc)
            return {"error": str(exc)[:300]}, 500
        info["ok"] = True
        return info

    def _register_routes(self) -> None:
        module = self._namespace()
        try:
            self.sdk.router.register_http_route(
                module_name=module,
                path="/api/mas-client",
                handler=self._api_mas_client,
                methods=["GET"],
                rate_limit="30/minute",
                summary="MatrixMetaBot MAS OAuth client status",
                tags=["MatrixMetaBot"],
            )
        except Exception as exc:
            self.logger.warning(f"注册 MAS 客户端状态路由失败: {exc}")
        web = self._runtime_required.web
        if web is None:
            self.logger.warning("领取页未初始化，跳过领取路由注册")
            return
        try:
            self.sdk.router.register_http_route(
                module_name=module,
                path="/claim",
                handler=web.page,
                methods=["GET"],
                summary="MatrixMetaBot one-time token claim page",
                tags=["MatrixMetaBot"],
            )
            self.sdk.router.register_http_route(
                module_name=module,
                path="/api/claim",
                handler=web.claim,
                methods=["POST"],
                rate_limit="10/minute",
                summary="Consume a one-time claim code",
                tags=["MatrixMetaBot"],
            )
            self.sdk.router.register_http_route(
                module_name=module,
                path="/claim.css",
                handler=web.css,
                methods=["GET"],
                summary="MatrixMetaBot claim page styles",
                tags=["MatrixMetaBot"],
            )
            self.sdk.router.register_http_route(
                module_name=module,
                path="/claim.js",
                handler=web.js,
                methods=["GET"],
                summary="MatrixMetaBot claim page script",
                tags=["MatrixMetaBot"],
            )
        except Exception as exc:
            self.logger.warning(f"注册领取路由失败: {exc}")

    # ------------------------------------------------------------ Dashboard
    def _register_dashboard_view(self) -> None:
        try:
            dashboard = getattr(self.sdk, "Dashboard", None)
        except Exception:
            dashboard = None
        if not dashboard:
            return
        module = self._namespace()
        html_content = """
<h1 class="page-title">MatrixMetaBot</h1>
<p style="color:var(--tx-s);margin-bottom:16px">MAS OAuth 客户端注册状态</p>
<div class="card">
  <div class="card-header">OAuth 客户端</div>
  <div class="card-body">
    <p>模式：<strong id="mmb-mas-mode">加载中…</strong></p>
    <p>client_id：<code id="mmb-mas-client-id">—</code></p>
    <p id="mmb-mas-hint" style="color:var(--tx-s);margin-top:8px"></p>
    <div style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap">
      <button class="btn btn-secondary" onclick="refreshMatrixMetaBotMasClient(false)">刷新</button>
      <button class="btn btn-primary" onclick="refreshMatrixMetaBotMasClient(true)">注册 / 重试</button>
      <button class="btn btn-secondary" onclick="copyMatrixMetaBotClientId()">复制 client_id</button>
    </div>
  </div>
</div>
"""
        js_content = """
async function loadMatrixMetaBotView() {
  await refreshMatrixMetaBotMasClient(true);
}
async function refreshMatrixMetaBotMasClient(register) {
  const modeEl = document.getElementById('mmb-mas-mode');
  const idEl = document.getElementById('mmb-mas-client-id');
  const hintEl = document.getElementById('mmb-mas-hint');
  if (!modeEl || !idEl || !hintEl) return;
  modeEl.textContent = register ? '注册中…' : '加载中…';
  hintEl.textContent = '';
  try {
    const url = '/__MODULE__/api/mas-client' + (register ? '?register=1' : '');
    const resp = await fetch(url, {
      headers: {'Authorization': 'Bearer ' + (localStorage.getItem('__ep_tk__') || '')}
    });
    const data = await resp.json();
    if (!resp.ok || data.error) {
      modeEl.textContent = '读取失败';
      hintEl.textContent = data.error || ('HTTP ' + resp.status);
      return;
    }
    const labels = {dynamic: '动态注册', static: '静态配置', none: '未启用'};
    modeEl.textContent = (labels[data.mode] || data.mode || '未知') +
      (data.registered ? '（已注册）' : '（未注册）');
    idEl.textContent = data.client_id || '—';
    if (data.mode === 'dynamic' && data.client_id) {
      hintEl.textContent = '请把该 client_id 加入 MAS 配置文件的 policy.data.admin_clients，然后重载 MAS。';
    } else if (data.mode === 'none') {
      hintEl.textContent = '当前没有可用的 MAS OAuth 客户端配置。';
    }
  } catch (e) {
    modeEl.textContent = '读取失败';
    hintEl.textContent = String(e);
  }
}
function copyMatrixMetaBotClientId() {
  const idEl = document.getElementById('mmb-mas-client-id');
  if (!idEl || !idEl.textContent || idEl.textContent === '—') return;
  navigator.clipboard.writeText(idEl.textContent);
}
""".replace("__MODULE__", module)
        try:
            dashboard.register_view(
                id=MODULE_NAME,
                title="MatrixMetaBot",
                title_en="MatrixMetaBot",
                icon_svg=(
                    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
                    'stroke-width="2"><rect x="3" y="11" width="18" height="10" '
                    'rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>'
                ),
                html_content=html_content,
                js_content=js_content,
                loader="loadMatrixMetaBotView",
                group="group_tools",
            )
        except Exception as exc:
            self.logger.warning(f"注册 Dashboard 视窗失败: {exc}")

    def _unregister_dashboard_view(self) -> None:
        try:
            dashboard = getattr(self.sdk, "Dashboard", None)
            if dashboard:
                dashboard.unregister_view(MODULE_NAME)
        except Exception as exc:
            self.logger.warning(f"注销 Dashboard 视窗失败: {exc}")

    # ------------------------------------------------------------ 清理 / 格式化
    @staticmethod
    def _format_time(value: Any) -> str:
        try:
            return datetime.fromtimestamp(float(value)).strftime("%Y-%m-%d %H:%M")
        except Exception:
            return "—"

    def _format_info(self, record: ProjectRecord) -> str:
        now = time.time()
        token_expiry = (
            "never" if not record.token_expires_at else self._format_time(record.token_expires_at)
        )
        claim = "none"
        if record.claim_hash and record.claim_expires_at > now:
            claim = self._format_time(record.claim_expires_at)
        lines = [
            self._t("info_header", project=record.project),
            f"Bot: {record.user_id}",
            f"Backend: {record.backend}",
            f"Status: {record.status}",
            f"Creator: {record.creator}",
            f"Device ID: {record.device_id or '—'}",
            f"Auto-join rooms: {'keep' if record.keep_auto_join_rooms else 'leave'}",
            f"Token expires: {token_expiry}",
            f"Claim expires: {claim}",
            f"Created: {self._format_time(record.created_at)}",
        ]
        if record.last_error:
            if record.last_error.startswith("profile:"):
                lines.append(f"Last error: {self._t('profile_pending')}")
            else:
                lines.append(f"Last error: {self._t('generic_error', error='see logs')}")
        return "\n".join(lines)
