"""配置的类型化视图：默认值、范围收敛与后端签名集中在这里。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from .config import (
    DEFAULT_AVATAR_MAX_BYTES,
    DEFAULT_CLAIM_TTL_MINUTES,
    DEFAULT_CLEANUP_INTERVAL_SECONDS,
    DEFAULT_LOCALPART_SUFFIX,
    DEFAULT_PROFILE_TOKEN_TTL_SECONDS,
    DEFAULT_PROJECT_TOKEN_TTL_DAYS,
    MAX_AVATAR_MAX_BYTES,
    MAX_CLAIM_TTL_MINUTES,
    MAX_CLEANUP_INTERVAL_SECONDS,
    MAX_PROFILE_TOKEN_TTL_SECONDS,
    MAX_PROJECT_TOKEN_TTL_DAYS,
    MIN_AVATAR_MAX_BYTES,
    MIN_CLAIM_TTL_MINUTES,
    MIN_CLEANUP_INTERVAL_SECONDS,
    MIN_PROFILE_TOKEN_TTL_SECONDS,
    MIN_PROJECT_TOKEN_TTL_DAYS,
    MasConfig,
    mas_config,
    mas_has_static_client,
    mas_is_configured,
    mas_is_partial,
    normalized_backend,
    value,
)
from .models import ConfigError


def _bounded_int(
    raw: Any,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    try:
        number = int(raw)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def _reserved_items(raw: Any) -> list[Any]:
    if isinstance(raw, str):
        return [raw]
    return list(raw or [])


def _unique_strings(raw: Any) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for item in _reserved_items(raw):
        text = str(item).strip()
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return tuple(result)


@dataclass(frozen=True)
class ProvisioningPolicy:
    """一次配置读取的稳定快照，避免默认值和范围散落在各模块。"""

    backend: str
    admin_account: str
    public_base_url: str
    allow_insecure_http: bool
    claim_ttl_minutes: int
    cleanup_interval_seconds: int
    secret_key: str
    project_token_ttl_days: int
    profile_token_ttl_seconds: int
    localpart_suffix: str
    allow_remote_owners: bool
    avatar_max_bytes: int
    default_avatar_mxc: str
    auto_join_rooms: tuple[str, ...]
    reserved_localparts: frozenset[str]
    mas: MasConfig

    @classmethod
    def from_config(cls, cfg: Any) -> "ProvisioningPolicy":
        try:
            backend = normalized_backend(cfg)
        except ValueError as exc:
            raise ConfigError(
                str(exc),
                code="config_error",
                params={"error": str(exc)},
            ) from exc
        mas = replace(mas_config(cfg))
        return cls(
            backend=backend,
            admin_account=str(value(cfg, "admin_account", "") or "").strip(),
            public_base_url=str(value(cfg, "public_base_url", "") or "").strip(),
            allow_insecure_http=bool(value(cfg, "allow_insecure_http", False)),
            claim_ttl_minutes=_bounded_int(
                value(cfg, "claim_ttl_minutes", DEFAULT_CLAIM_TTL_MINUTES),
                default=DEFAULT_CLAIM_TTL_MINUTES,
                minimum=MIN_CLAIM_TTL_MINUTES,
                maximum=MAX_CLAIM_TTL_MINUTES,
            ),
            cleanup_interval_seconds=_bounded_int(
                value(cfg, "cleanup_interval_seconds", DEFAULT_CLEANUP_INTERVAL_SECONDS),
                default=DEFAULT_CLEANUP_INTERVAL_SECONDS,
                minimum=MIN_CLEANUP_INTERVAL_SECONDS,
                maximum=MAX_CLEANUP_INTERVAL_SECONDS,
            ),
            secret_key=str(value(cfg, "secret_key", "") or ""),
            project_token_ttl_days=_bounded_int(
                value(cfg, "project_token_ttl_days", DEFAULT_PROJECT_TOKEN_TTL_DAYS),
                default=DEFAULT_PROJECT_TOKEN_TTL_DAYS,
                minimum=MIN_PROJECT_TOKEN_TTL_DAYS,
                maximum=MAX_PROJECT_TOKEN_TTL_DAYS,
            ),
            profile_token_ttl_seconds=_bounded_int(
                value(cfg, "profile_token_ttl_seconds", DEFAULT_PROFILE_TOKEN_TTL_SECONDS),
                default=DEFAULT_PROFILE_TOKEN_TTL_SECONDS,
                minimum=MIN_PROFILE_TOKEN_TTL_SECONDS,
                maximum=MAX_PROFILE_TOKEN_TTL_SECONDS,
            ),
            localpart_suffix=(
                str(value(cfg, "localpart_suffix", DEFAULT_LOCALPART_SUFFIX) or "")
                .strip()
                or DEFAULT_LOCALPART_SUFFIX
            ),
            allow_remote_owners=bool(value(cfg, "allow_remote_owners", False)),
            avatar_max_bytes=_bounded_int(
                value(cfg, "avatar_max_bytes", DEFAULT_AVATAR_MAX_BYTES),
                default=DEFAULT_AVATAR_MAX_BYTES,
                minimum=MIN_AVATAR_MAX_BYTES,
                maximum=MAX_AVATAR_MAX_BYTES,
            ),
            default_avatar_mxc=str(value(cfg, "default_avatar_mxc", "") or "").strip(),
            auto_join_rooms=_unique_strings(value(cfg, "auto_join_rooms", [])),
            reserved_localparts=frozenset(
                str(item).strip().lower()
                for item in _reserved_items(value(cfg, "reserved_localparts", []))
                if str(item).strip()
            ),
            mas=mas,
        )

    @property
    def mas_configured(self) -> bool:
        return mas_is_configured(self.mas)

    @property
    def mas_partial(self) -> bool:
        return mas_is_partial(self.mas)

    @property
    def mas_static_client(self) -> bool:
        return mas_has_static_client(self.mas)

    def signature(self) -> tuple:
        """影响后端构造/行为的字段快照。"""
        return (
            self.backend,
            self.admin_account,
            self.mas.base_url,
            self.mas.client_id,
            self.mas.client_secret,
            self.mas.client_auth_method,
            self.mas.admin_scope,
            self.mas.scope_template,
            self.mas.scope_template_legacy,
            self.mas.skip_homeserver_check,
            self.mas.request_timeout,
            self.mas.dynamic_client,
            self.mas.client_uri,
            self.public_base_url,
            self.project_token_ttl_days,
            self.profile_token_ttl_seconds,
            self.avatar_max_bytes,
        )
