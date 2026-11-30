"""ErisPulse-MatrixMetaBot：Matrix 元机器人模块。"""

from __future__ import annotations

__all__ = ["Main", "__version__"]
__version__ = "0.8.0"


def __getattr__(name: str):
    if name == "Main":
        from .Core import Main

        return Main
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
