"""Strands adapter for the tool trajectory collector (Plan 80 BE-1).

Private module loaded lazily by ``buyer_api.tool_trajectory``: the
collector module itself imports no ``strands`` at top level, while
this module defines ``ToolTrajectoryHook`` at module level over the
strands hook API (the nested-class shape defeated mutmut's
trampoline; the class is identical otherwise).
"""

from typing import Any

from strands.hooks import HookProvider, HookRegistry
from strands.hooks.events import AfterToolCallEvent, BeforeToolCallEvent


def _tool_use_field(tool_use: Any, key: str) -> Any:
    if not isinstance(tool_use, dict):
        return None
    return tool_use.get(key)


class ToolTrajectoryHook(HookProvider):
    """Thin strands adapter over ``ToolTrajectoryCollector``."""

    def __init__(self, collector: Any) -> None:
        self.collector = collector

    def register_hooks(self, registry: HookRegistry) -> None:
        registry.add_callback(BeforeToolCallEvent, self.on_before_tool_call)
        registry.add_callback(AfterToolCallEvent, self.on_after_tool_call)

    def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
        try:
            tool_use = event.tool_use
            try:
                cancelled = event.cancel_tool
            except AttributeError:
                cancelled = False
            self.collector.before_tool_call(
                _tool_use_field(tool_use, "name"),
                _tool_use_field(tool_use, "toolUseId"),
                _tool_use_field(tool_use, "input"),
                cancelled=cancelled,
            )
        except Exception:  # noqa: BLE001  (never crash the tool call)
            return

    def on_after_tool_call(self, event: AfterToolCallEvent) -> None:
        try:
            tool_use = event.tool_use
            try:
                result = event.result
            except Exception:  # noqa: BLE001  (result degrades; outcome stands)
                result = None
            self.collector.after_tool_call(
                _tool_use_field(tool_use, "name"),
                _tool_use_field(tool_use, "toolUseId"),
                exception=getattr(event, "exception", None),
                duration=getattr(event, "duration", None),
                result=result,
            )
        except Exception:  # noqa: BLE001  (never crash the tool call)
            return
