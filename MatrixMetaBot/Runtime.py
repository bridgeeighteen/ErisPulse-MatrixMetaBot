"""运行时装配：策略、缓存、后端、交付与清理生命周期。"""

from __future__ import annotations

import asyncio
from typing import Any, Callable, Optional

from .Backends import MasBackend, select_backend
from .ClaimDelivery import ClaimDelivery
from .ClaimVault import TokenVault
from .ClaimWeb import ClaimWeb
from .CreateProjectFlow import CreateProjectFlow
from .MatrixClient import MatrixHTTP
from .models import ProvisionError
from .ProjectService import ProjectService
from .ProvisioningPolicy import ProvisioningPolicy
from .Provisioner import Provisioner
from .security import MatrixMembershipSource, PrivateChatGuard


class Runtime:
    """构造并持有命令层需要的全部协作者。"""

    def __init__(
        self,
        *,
        sdk: Any,
        logger: Any,
        config_getter: Callable[[], Any],
        module_name: str,
        translate: Callable[..., str],
    ):
        self.sdk = sdk
        self.logger = logger
        self._config_getter = config_getter
        self.module_name = module_name
        self._t = translate

        self._closed = False
        self._policy_cache: Optional[ProvisioningPolicy] = None
        self._backend = None
        self._backend_sig: Optional[tuple] = None
        self._backend_adapter = None
        self._vault: Optional[TokenVault] = None
        self._vault_key: Optional[str] = None
        self._http: Optional[MatrixHTTP] = None
        self._http_homeserver = ""
        self._mas_client_lock = asyncio.Lock()

        self.provisioner: Optional[Provisioner] = None
        self.projects: Optional[ProjectService] = None
        self.delivery: Optional[ClaimDelivery] = None
        self.web: Optional[ClaimWeb] = None
        self.guard: Optional[PrivateChatGuard] = None
        self.create_flow: Optional[CreateProjectFlow] = None

    # ------------------------------------------------------------ 生命周期
    @property
    def policy(self) -> ProvisioningPolicy:
        if self._policy_cache is None:
            self._policy_cache = ProvisioningPolicy.from_config(self._config_getter())
        return self._policy_cache

    def start(self) -> None:
        self._closed = False
        self.refresh()
        self.provisioner = Provisioner(
            self.sdk,
            self.logger,
            lambda: self.policy,
            self.get_backend,
            self.get_http,
            self.get_vault,
            storage=self.sdk.storage,
        )
        self.delivery = ClaimDelivery(
            policy_getter=lambda: self.policy,
            matrix_context_getter=self.matrix_context,
            store_getter=lambda: (
                self.provisioner.store if self.provisioner is not None else None
            ),
            router_base_url_getter=self.router_base_url,
            logger=self.logger,
            translate=self._t,
            namespace=self.module_name,
        )
        self.create_flow = CreateProjectFlow(
            provisioner=self.provisioner,
            delivery=self.delivery,
            policy_getter=lambda: self.policy,
            matrix_http_getter=self.get_http,
            logger=self.logger,
            translate=self._t,
        )
        self.projects = ProjectService(self.provisioner, self.create_flow)
        self.web = ClaimWeb(
            provisioner_getter=lambda: self.projects,
            translate=self._t,
            logger=self.logger,
        )
        self.guard = PrivateChatGuard(
            MatrixMembershipSource(self.matrix_context),
            self.logger,
        )

    def refresh(self) -> None:
        """配置变化后清除所有派生缓存。"""
        self._policy_cache = None
        self._backend = None
        self._backend_sig = None
        self._backend_adapter = None
        self._vault = None
        self._vault_key = None
        self._http = None
        self._http_homeserver = ""

    async def close(self) -> None:
        self._closed = True

    @property
    def closed(self) -> bool:
        return self._closed

    # ------------------------------------------------------------ Matrix
    def matrix_context(self) -> tuple[Any, str, str]:
        try:
            adapter = self.sdk.adapter.get("matrix")
        except Exception:
            adapter = None
        if adapter is None:
            raise ProvisionError(
                "MatrixAdapter is not loaded",
                code="matrix_adapter_missing",
            )
        try:
            enabled = dict(adapter.enabled_accounts or {})
        except Exception as exc:
            raise ProvisionError(
                f"cannot read MatrixAdapter accounts: {exc}",
                code="matrix_adapter_missing",
            ) from exc
        if not enabled:
            raise ProvisionError(
                "no enabled MatrixAdapter account",
                code="matrix_adapter_missing",
            )
        name = self.policy.admin_account
        if not name:
            if len(enabled) != 1:
                raise ProvisionError(
                    "admin_account is required with multiple enabled accounts",
                    code="admin_account_missing",
                )
            name = next(iter(enabled))
        if name not in enabled:
            raise ProvisionError(
                f"MatrixAdapter account not enabled: {name}",
                code="admin_account_missing",
            )
        account = enabled[name]
        homeserver = str(getattr(account, "homeserver", "") or "").rstrip("/")
        if not homeserver:
            raise ProvisionError(
                "MatrixAdapter account has no homeserver",
                code="matrix_adapter_missing",
            )
        return adapter, name, homeserver

    def router_base_url(self) -> str:
        try:
            urls = self.sdk.router.get_module_urls(self.module_name)
            return str((urls or {}).get("base_url") or "")
        except Exception:
            return ""

    def get_http(self) -> MatrixHTTP:
        _, _, homeserver = self.matrix_context()
        if self._http is None or self._http_homeserver != homeserver:
            self._http = MatrixHTTP(self.sdk, homeserver)
            self._http_homeserver = homeserver
        return self._http

    async def get_backend(self):
        policy = self.policy
        signature = policy.signature()
        try:
            current_adapter = self.sdk.adapter.get("matrix")
        except Exception:
            current_adapter = None
        if (
            self._backend is not None
            and self._backend_sig == signature
            and self._backend_adapter is current_adapter
        ):
            return self._backend
        adapter, account_name, _ = self.matrix_context()
        backend = select_backend(
            self.sdk,
            adapter,
            account_name,
            policy,
            self.get_http(),
            logger=self.logger,
            vault_getter=self.get_vault,
        )
        await backend.prepare()
        self._backend = backend
        self._backend_sig = signature
        self._backend_adapter = adapter
        return backend

    async def mas_client_status(self, *, register: bool = False) -> dict[str, Any]:
        """读取 MAS OAuth 客户端状态；register=True 时允许动态注册。"""
        policy = self.policy
        if policy.backend == "synapse" or not policy.mas_configured:
            return {
                "mode": "none",
                "client_id": "",
                "registered": False,
                "base_url": policy.mas.base_url,
                "client_uri": policy.mas.client_uri or policy.public_base_url,
                "admin_scope": policy.mas.admin_scope or "urn:mas:admin",
            }
        backend = self._backend
        if not isinstance(backend, MasBackend):
            backend = MasBackend(
                self.sdk,
                None,
                "",
                policy,
                self._http,
                logger=self.logger,
                vault_getter=self.get_vault,
            )
        async with self._mas_client_lock:
            return await backend.mas_client_status(register=register)

    def get_vault(self) -> TokenVault:
        key = self.policy.secret_key
        if self._vault is None or self._vault_key != key:
            if self._vault is not None:
                self.logger.warning(
                    "Claim 加密密钥已变化；旧的待领取链接可能无法解密，"
                    "cleanup 会回收对应 Token"
                )
            try:
                self._vault = TokenVault(key)
            except Exception as exc:
                raise ProvisionError(
                    f"cannot initialize claim token vault: {exc}",
                    code="vault_error",
                ) from exc
            self._vault_key = key
        return self._vault

    # ------------------------------------------------------------ 清理
    async def cleanup_loop(self) -> None:
        while not self._closed:
            await asyncio.sleep(self.policy.cleanup_interval_seconds)
            if self._closed:
                return
            try:
                if self.projects is not None:
                    cleaned = await self.projects.cleanup_expired()
                    if cleaned:
                        self.logger.info("已清理 %s 个过期领取记录", cleaned)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self.logger.warning("清理过期领取记录失败: %s", exc)
