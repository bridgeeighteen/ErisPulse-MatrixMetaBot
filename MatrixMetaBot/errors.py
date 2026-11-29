"""把稳定的领域错误码翻译成用户可见文案的边界。"""

from __future__ import annotations

from typing import Any, Callable

from .i18n import Messages


def error_key(code: str) -> str:
    key = str(code or "")
    if key and not key.startswith("_") and hasattr(Messages, key):
        return key
    return "generic_error"


def public_message(exc: Exception, translate: Callable[..., str]) -> str:
    """把一个异常映射为当前语言的用户文案；未知错误只暴露通用信息。"""
    code = str(getattr(exc, "code", "") or "")
    key = error_key(code)
    if key == "generic_error":
        return translate("generic_error", error="see logs")
    params = getattr(exc, "params", None)
    values: dict[str, Any] = dict(params) if isinstance(params, dict) else {}
    return translate(key, **values)
