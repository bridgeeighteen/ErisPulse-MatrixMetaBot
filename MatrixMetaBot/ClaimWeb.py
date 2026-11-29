"""一次性领取页的 HTTP 表面：静态资源、页面与领取 API。"""

from __future__ import annotations

from functools import lru_cache
from importlib import resources
from typing import Any, Callable, Optional

from .errors import public_message
from .models import ClaimError, ProvisionError

_CLAIM_PAGE_HEADERS = {
    "Cache-Control": "no-store, max-age=0",
    "Pragma": "no-cache",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "X-Robots-Tag": "noindex, nofollow",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

_CLAIM_CSP = (
    "default-src 'none'; "
    "style-src 'self'; "
    "script-src 'self'; "
    "connect-src 'self'; "
    "img-src 'self' data:; "
    "base-uri 'none'; "
    "form-action 'none'; "
    "frame-ancestors 'none'"
)

_CLAIM_API_HEADERS = {
    "Cache-Control": "no-store, max-age=0",
    "Pragma": "no-cache",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "X-Robots-Tag": "noindex, nofollow",
    "Content-Type": "application/json; charset=utf-8",
}
_CLAIM_API_CSP = "default-src 'none'; frame-ancestors 'none'"

_ASSET_HEADERS = {
    "Cache-Control": "public, max-age=300",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin",
}

_ASSET_TYPES = {
    "claim.html": "text/html; charset=utf-8",
    "claim.css": "text/css; charset=utf-8",
    "claim.js": "text/javascript; charset=utf-8",
}


@lru_cache(maxsize=4)
def _asset_bytes(name: str) -> bytes:
    if name not in _ASSET_TYPES:
        raise KeyError(name)
    return resources.files("MatrixMetaBot").joinpath("web", name).read_bytes()


def claim_page_html() -> str:
    """返回领取页 HTML；样式与脚本位于同目录的静态资源。"""
    return _asset_bytes("claim.html").decode("utf-8")


def claim_asset(name: str) -> tuple[bytes, str]:
    """返回静态资源内容与 Content-Type。"""
    if name not in _ASSET_TYPES:
        raise KeyError(name)
    return _asset_bytes(name), _ASSET_TYPES[name]


def _html_response(content: str, headers: dict[str, str]) -> Any:
    try:
        from fastapi.responses import HTMLResponse

        return HTMLResponse(content=content, headers=headers)
    except Exception:
        return content, 200, {**headers, "Content-Type": "text/html; charset=utf-8"}


def _asset_response(content: bytes, media_type: str) -> Any:
    try:
        from fastapi.responses import Response

        return Response(content=content, media_type=media_type, headers=dict(_ASSET_HEADERS))
    except Exception:
        return content.decode("utf-8"), 200, {**_ASSET_HEADERS, "Content-Type": media_type}


class ClaimWeb:
    """领取页的单一 HTTP 接口，隔离路由、响应头与 JSON 错误映射。"""

    def __init__(
        self,
        *,
        provisioner_getter: Callable[[], Optional[Any]],
        translate: Callable[..., str],
        logger: Any,
    ):
        self._provisioner_getter = provisioner_getter
        self._t = translate
        self.logger = logger

    def page(self, request: Any = None) -> Any:
        headers = dict(_CLAIM_PAGE_HEADERS)
        headers["Content-Security-Policy"] = _CLAIM_CSP
        return _html_response(claim_page_html(), headers)

    def css(self, request: Any = None) -> Any:
        content, media_type = claim_asset("claim.css")
        return _asset_response(content, media_type)

    def js(self, request: Any = None) -> Any:
        content, media_type = claim_asset("claim.js")
        return _asset_response(content, media_type)

    async def claim(self, request: Any) -> Any:
        headers = dict(_CLAIM_API_HEADERS)
        headers["Content-Security-Policy"] = _CLAIM_API_CSP
        try:
            payload = await request.json()
        except Exception:
            return {"ok": False, "error": self._t("invalid_request")}, 400, headers
        if not isinstance(payload, dict):
            return {"ok": False, "error": self._t("invalid_request")}, 400, headers
        code = payload.get("code")
        if not isinstance(code, str) or not code:
            return {"ok": False, "error": self._t("claim_invalid")}, 404, headers
        try:
            provisioner = self._provisioner_getter()
            if provisioner is None:
                return {"ok": False, "error": self._t("module_not_loaded")}, 503, headers
            claim = await provisioner.claim(code)
            return claim.to_public_dict(), 200, headers
        except ClaimError as exc:
            return {"ok": False, "error": public_message(exc, self._t)}, 404, headers
        except ProvisionError as exc:
            self.logger.error("领取失败: %s", exc, exc_info=True)
            return {"ok": False, "error": self._t("claim_unavailable")}, 503, headers
        except Exception as exc:
            self.logger.error("领取异常: %s", exc, exc_info=True)
            return {"ok": False, "error": self._t("claim_unavailable")}, 503, headers
