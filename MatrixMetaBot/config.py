"""MatrixMetaBot 配置声明。

配置键为模块注册名 ``MatrixMetaBot``，对应 config.toml 的
``[MatrixMetaBot]`` 段。MAS 的敏感凭据放在嵌套的 ``[MatrixMetaBot.mas]``。
"""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from typing import Any

try:  # 允许在未安装 ErisPulse 的纯单元测试环境中导入
    from ErisPulse.Core.Bases import BaseConfig
except Exception:  # pragma: no cover - 运行时由 ErisPulse 提供
    BaseConfig = object  # type: ignore[assignment,misc]

DEFAULT_SCOPE_TEMPLATE = (
    "urn:matrix:client:api:* "
    "urn:matrix:client:device:{device_id}"
)
DEFAULT_SCOPE_TEMPLATE_LEGACY = (
    "urn:matrix:org.matrix.msc2967.client:api:* "
    "urn:matrix:org.matrix.msc2967.client:device:{device_id}"
)
DEFAULT_RESERVED = [
    "bot",
    "admin",
    "admin_bot",
    "administrator",
    "administrator_bot",
    "root",
    "root_bot",
    "metabot",
    "metabot_bot",
    "matrixmetabot",
    "matrixmetabot_bot",
    "support",
    "support_bot",
]

DEFAULT_CLAIM_TTL_MINUTES = 15
MIN_CLAIM_TTL_MINUTES = 1
MAX_CLAIM_TTL_MINUTES = 1440

DEFAULT_CLEANUP_INTERVAL_SECONDS = 300
MIN_CLEANUP_INTERVAL_SECONDS = 60
MAX_CLEANUP_INTERVAL_SECONDS = 86400

DEFAULT_PROJECT_TOKEN_TTL_DAYS = 0
MIN_PROJECT_TOKEN_TTL_DAYS = 0
MAX_PROJECT_TOKEN_TTL_DAYS = 3650

DEFAULT_PROFILE_TOKEN_TTL_SECONDS = 300
MIN_PROFILE_TOKEN_TTL_SECONDS = 60
MAX_PROFILE_TOKEN_TTL_SECONDS = 3600

DEFAULT_LOCALPART_SUFFIX = "_bot"

DEFAULT_AVATAR_MAX_BYTES = 2 * 1024 * 1024
MIN_AVATAR_MAX_BYTES = 1024
MAX_AVATAR_MAX_BYTES = 20 * 1024 * 1024


@dataclass
class MasConfig(BaseConfig):
    """MAS Admin API 配置（client credentials）。"""

    _schema_meta = {
        "group_labels": {
            "connection": "MAS 连接",
            "advanced": "MAS 高级",
        }
    }

    base_url: str = field(
        default="",
        metadata={
            "description": "MAS 基础地址，例如 https://mas.example.com",
            "env": "MATRIXMETABOT_MAS_BASE_URL",
            "ui": {"widget": "text", "group": "connection", "order": 1},
        },
    )
    client_id: str = field(
        default="",
        metadata={
            "description": "静态 MAS Admin API OAuth 客户端 ID（需加入 policy.data.admin_clients）",
            "env": "MATRIXMETABOT_MAS_CLIENT_ID",
            "ui": {"widget": "text", "group": "connection", "order": 4},
        },
    )
    client_secret: str = field(
        default="",
        metadata={
            "description": "静态 MAS Admin API OAuth 客户端密钥",
            "secret": True,
            "env": "MATRIXMETABOT_MAS_CLIENT_SECRET",
            "ui": {"widget": "password", "group": "connection", "order": 5},
        },
    )
    client_auth_method: str = field(
        default="basic",
        metadata={
            "description": "客户端认证方式：basic 或 post",
            "ui": {
                "widget": "select",
                "group": "connection",
                "order": 6,
                "options": [
                    {"label": "client_secret_basic", "value": "basic"},
                    {"label": "client_secret_post", "value": "post"},
                ],
            },
        },
    )
    admin_scope: str = field(
        default="urn:mas:admin",
        metadata={
            "description": "MAS Admin API scope",
            "ui": {"widget": "text", "group": "advanced", "order": 1},
        },
    )
    scope_template: str = field(
        default=DEFAULT_SCOPE_TEMPLATE,
        metadata={
            "description": "项目 Token scope 模板，必须包含 {device_id}",
            "ui": {"widget": "text", "group": "advanced", "order": 2},
        },
    )
    scope_template_legacy: str = field(
        default=DEFAULT_SCOPE_TEMPLATE_LEGACY,
        metadata={
            "description": "旧版 MAS 的 MSC2967 scope 模板；留空则不做兼容重试",
            "ui": {"widget": "text", "group": "advanced", "order": 3},
        },
    )
    skip_homeserver_check: bool = field(
        default=False,
        metadata={
            "description": "创建 MAS 用户时跳过家服务器用户名检查（不推荐）",
            "ui": {"widget": "switch", "group": "advanced", "order": 4},
        },
    )
    request_timeout: float = field(
        default=15.0,
        metadata={
            "description": "MAS Admin API 请求超时（秒）",
            "ui": {"widget": "number", "group": "advanced", "order": 5, "min": 1, "max": 120},
        },
    )
    dynamic_client: bool = field(
        default=True,
        metadata={
            "description": (
                "默认通过 MAS 动态客户端注册（RFC 7591）自动创建 OAuth 客户端；"
                "生成的 client_id 需加入 policy.data.admin_clients。"
                "配置完整静态凭据时优先使用静态客户端"
            ),
            "env": "MATRIXMETABOT_MAS_DYNAMIC_CLIENT",
            "ui": {"widget": "switch", "group": "connection", "order": 2},
        },
    )
    client_uri: str = field(
        default="",
        metadata={
            "description": (
                "动态注册时提交的 client_uri；留空则使用 public_base_url，"
                "再回退到 MAS base_url"
            ),
            "env": "MATRIXMETABOT_MAS_CLIENT_URI",
            "ui": {"widget": "text", "group": "connection", "order": 3},
        },
    )


@dataclass
class MatrixMetaBotConfig(BaseConfig):
    """MatrixMetaBot 主配置。"""

    _schema_meta = {
        "group_labels": {
            "basic": "基本设置",
            "claim": "领取页与密钥",
            "provisioning": "项目创建",
            "advanced": "高级",
            "mas": "MAS 后端",
        }
    }

    backend: str = field(
        default="auto",
        metadata={
            "description": "后端家服务器管理接口",
            "ui": {
                "widget": "select",
                "group": "basic",
                "order": 1,
                "options": [
                    {"label": "自动选择", "value": "auto"},
                    {"label": "Synapse Admin API", "value": "synapse"},
                    {"label": "MAS Admin API", "value": "mas"},
                ],
            },
        },
    )
    admin_account: str = field(
        default="",
        metadata={
            "description": "Matrix 适配器元机器人账户名；为空时仅允许单启用账户",
            "ui": {"widget": "text", "group": "basic", "order": 2},
        },
    )
    public_base_url: str = field(
        default="",
        metadata={
            "description": "一次性领取页面的公开 HTTPS 根地址，例如 https://bot.example.com",
            "ui": {"widget": "text", "group": "claim", "order": 1},
        },
    )
    allow_insecure_http: bool = field(
        default=False,
        metadata={
            "description": "允许 http://localhost 领取页（仅本地开发）",
            "ui": {"widget": "switch", "group": "claim", "order": 2},
        },
    )
    claim_ttl_minutes: int = field(
        default=DEFAULT_CLAIM_TTL_MINUTES,
        metadata={
            "description": "一次性领取链接有效期（分钟）",
            "ui": {
                "widget": "number",
                "group": "claim",
                "order": 3,
                "min": MIN_CLAIM_TTL_MINUTES,
                "max": MAX_CLAIM_TTL_MINUTES,
            },
        },
    )
    cleanup_interval_seconds: int = field(
        default=DEFAULT_CLEANUP_INTERVAL_SECONDS,
        metadata={
            "description": "过期 Claim 清理任务间隔（秒）",
            "ui": {
                "widget": "number",
                "group": "claim",
                "order": 4,
                "min": MIN_CLEANUP_INTERVAL_SECONDS,
                "max": MAX_CLEANUP_INTERVAL_SECONDS,
            },
        },
    )
    secret_key: str = field(
        default="",
        metadata={
            "description": "领取 Token 加密密钥；为空则使用环境变量或 data/MatrixMetaBot/claim.key",
            "secret": True,
            "env": "MATRIXMETABOT_SECRET_KEY",
            "ui": {"widget": "password", "group": "claim", "order": 5},
        },
    )
    project_token_ttl_days: int = field(
        default=DEFAULT_PROJECT_TOKEN_TTL_DAYS,
        metadata={
            "description": "MAS 项目 Token 有效期（天，0 = 不过期）；Synapse 后端忽略此项",
            "ui": {
                "widget": "number",
                "group": "provisioning",
                "order": 1,
                "min": MIN_PROJECT_TOKEN_TTL_DAYS,
                "max": MAX_PROJECT_TOKEN_TTL_DAYS,
            },
        },
    )
    profile_token_ttl_seconds: int = field(
        default=DEFAULT_PROFILE_TOKEN_TTL_SECONDS,
        metadata={
            "description": "后期修改资料时临时 Token 的有效期（秒）",
            "ui": {
                "widget": "number",
                "group": "provisioning",
                "order": 2,
                "min": MIN_PROFILE_TOKEN_TTL_SECONDS,
                "max": MAX_PROFILE_TOKEN_TTL_SECONDS,
            },
        },
    )
    localpart_suffix: str = field(
        default=DEFAULT_LOCALPART_SUFFIX,
        metadata={
            "description": "Bot localpart 后缀；最终 localpart 必须以 bot 结尾",
            "ui": {"widget": "text", "group": "provisioning", "order": 3},
        },
    )
    allow_remote_owners: bool = field(
        default=False,
        metadata={
            "description": "允许把项目归属给远程家服务器用户",
            "ui": {"widget": "switch", "group": "provisioning", "order": 4},
        },
    )
    avatar_max_bytes: int = field(
        default=DEFAULT_AVATAR_MAX_BYTES,
        metadata={
            "description": "头像最大字节数",
            "ui": {
                "widget": "number",
                "group": "provisioning",
                "order": 5,
                "min": MIN_AVATAR_MAX_BYTES,
                "max": MAX_AVATAR_MAX_BYTES,
            },
        },
    )
    default_avatar_mxc: str = field(
        default="",
        metadata={
            "description": "新 Bot 的默认头像 MXC URI（可选）",
            "ui": {"widget": "text", "group": "provisioning", "order": 6},
        },
    )
    auto_join_rooms: list[str] = field(
        default_factory=list,
        metadata={
            "description": "实例新账户自动加入的房间 ID/别名列表；创建时可选择让新 Bot 退出",
            "ui": {"widget": "tags", "group": "provisioning", "order": 7},
        },
    )
    reserved_localparts: list[str] = field(
        default_factory=lambda: list(DEFAULT_RESERVED),
        metadata={
            "description": "禁止使用的 localpart（最终值，不含 @ 与服务器名）",
            "ui": {"widget": "tags", "group": "advanced", "order": 1},
        },
    )
    mas: MasConfig = field(
        default_factory=MasConfig,
        metadata={
            "description": "MAS Admin API 配置",
            "ui": {"group": "mas", "order": 1},
        },
    )


def value(cfg: Any, name: str, default: Any = None) -> Any:
    """同时支持 dataclass 与 dict 的配置读取。"""
    if isinstance(cfg, dict):
        return cfg.get(name, default)
    return getattr(cfg, name, default)


def _env_bool(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


def mas_config(cfg: Any) -> MasConfig:
    """返回规范化的 MasConfig（兼容 dict 配置快照与环境变量兜底）。"""
    raw = value(cfg, "mas", None)
    if isinstance(raw, MasConfig):
        result = raw
    elif isinstance(raw, dict):
        known = {f for f in MasConfig.__dataclass_fields__}
        result = MasConfig(**{k: v for k, v in raw.items() if k in known})
    else:
        result = MasConfig()
    if not result.base_url:
        result.base_url = os.environ.get("MATRIXMETABOT_MAS_BASE_URL", "")
    if not result.client_id:
        result.client_id = os.environ.get("MATRIXMETABOT_MAS_CLIENT_ID", "")
    if not result.client_secret:
        result.client_secret = os.environ.get("MATRIXMETABOT_MAS_CLIENT_SECRET", "")
    if not result.dynamic_client:
        result.dynamic_client = _env_bool("MATRIXMETABOT_MAS_DYNAMIC_CLIENT")
    if not result.client_uri:
        result.client_uri = os.environ.get("MATRIXMETABOT_MAS_CLIENT_URI", "")
    return result


def mas_has_static_client(mas: MasConfig) -> bool:
    """静态 client_id/client_secret 是否齐全；动态模式下它们优先于动态注册。"""
    return bool(mas.client_id and mas.client_secret)


def mas_is_configured(mas: MasConfig) -> bool:
    if not mas.base_url:
        return False
    return bool(mas.dynamic_client or mas_has_static_client(mas))


def mas_is_partial(mas: MasConfig) -> bool:
    if mas_is_configured(mas):
        return False
    # dynamic_client 默认开启，不能单独视为“配置了一部分 MAS”；
    # 只有 base_url 或静态凭据的残缺组合才值得在 auto 模式下报错。
    fields = [mas.base_url, mas.client_id, mas.client_secret]
    return any(fields)


def normalized_backend(cfg: Any) -> str:
    mode = str(value(cfg, "backend", "auto") or "auto").strip().lower()
    if mode not in ("auto", "synapse", "mas"):
        raise ValueError(f"未知 backend: {mode!r}")
    return mode
