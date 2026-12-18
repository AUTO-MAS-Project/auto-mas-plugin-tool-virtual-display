"""虚拟显示器的独立配置、任务订阅和本机工具接口。"""

from __future__ import annotations

import sys
from dataclasses import asdict
from typing import Annotated, Literal, cast

from auto_mas_core import (
    Config,
    ConfigGroup,
    TagItem,
    TaskMode,
    ToolDecl,
    ToolEntry,
    ToolPlugin,
    UiVisibility,
    Virtual,
    config_manager,
    plugin_route,
    ui,
    ui_visibility,
    virtual_field,
)
from auto_mas_core.execution_session import is_worker
from auto_mas_core.host import core
from auto_mas_core.host.config_errors import ReportableError
from auto_mas_core.host.models_task import TaskItem
from auto_mas_core.host.utils import is_remote_request
from fastapi import HTTPException
from pydantic import Field, PrivateAttr

from .driver import Output
from .guard import DesktopGuard, Status, desktop_busy


def text(key: str) -> str:
    return core.I18n.plugin_text("virtual_display", f"panel.{key}")


class VirtualDisplayTool(ToolEntry):
    class DisplaySettings(ConfigGroup):
        auto_attach: Annotated[bool, ui(span=12)] = Field(
            False, description="启用虚拟显示器"
        )
        refresh: Annotated[Literal["60 Hz", "30 Hz"], ui(span=12)] = Field(
            "60 Hz", description="刷新率"
        )
        state: Virtual[str] = Field(default=None, description="驱动与显示状态")
        detail: Virtual[str] = Field(default=None, description="当前挂载设备")
        result: Virtual[str] = Field(default=None, description="最近一次检测结果")

    display: DisplaySettings = Field(
        default_factory=DisplaySettings, description="桌面守卫"
    )
    _status: Status = PrivateAttr(default_factory=Status)

    @property
    def hz(self) -> int:
        return 30 if self.display.refresh == "30 Hz" else 60

    @ui_visibility("display.auto_attach")
    def enabled_visibility(self) -> UiVisibility:
        if is_worker() or is_remote_request() or sys.platform != "win32":
            return UiVisibility.DISABLE
        if not self.display.auto_attach and self._status.driver != "ready":
            return UiVisibility.DISABLE
        return UiVisibility.SHOW

    @ui_visibility("display.refresh")
    def refresh_visibility(self) -> UiVisibility:
        if not self.display.auto_attach or self._status.device:
            return UiVisibility.DISABLE
        return self.enabled_visibility()

    @virtual_field("display.state")
    def state(self) -> str:
        status = self._status
        if sys.platform != "win32" or is_worker():
            return "unsupported"
        if status.error:
            return status.error
        if status.waiting:
            return "waiting"
        if status.device:
            return "attached"
        return status.driver

    @virtual_field("display.detail")
    def detail(self) -> str:
        return " · ".join(filter(None, (self._status.device, self._status.mode)))

    @virtual_field("display.result")
    def result(self) -> str:
        return self._status.result

    @virtual_field("ui.tag")
    def compute_tag(self) -> TagItem:
        state = self.state()
        if state == "ready":
            state = "watching" if self.display.auto_attach else "off"
        colors = {
            "off": "default",
            "pending": "default",
            "watching": "blue",
            "waiting": "orange",
            "attached": "green",
            "missing": "orange",
        }
        return TagItem(
            text=text("tag." + (state if state in colors else "error")),
            color=colors.get(state, "red"),
        )


def needs_desktop(task: TaskItem) -> bool:
    return task.info.mode == TaskMode.AUTO_PROXY and bool(
        task.execution.script_before
        or task.execution.script_after
        or any(
            script.info.execution_session.kind == "main"
            for script in task.scripts.values()
        )
    )


class VirtualDisplayPlugin(ToolPlugin):
    tool_type_key = "virtual_display"
    decl = ToolDecl(tool_class=VirtualDisplayTool)
    guard: DesktopGuard | None = None
    _subscriptions = ()

    def _entry(self) -> VirtualDisplayTool | None:
        # 启动时先启用插件，之后宿主才激活工具配置集合。
        return cast(VirtualDisplayTool | None, next(iter(self.instances()), None))

    async def on_enable(self) -> None:
        if sys.platform != "win32" or is_worker():
            return
        guard = DesktopGuard(
            Output(Config.data_path / "virtual_display" / "holding.json"),
            self._entry,
            self.background_tasks,
            text,
        )
        self.guard = guard

        async def ensure_now():
            entry = self._entry()
            if not guard.stopped and entry and entry.display.auto_attach:
                await guard.tick(immediate=True)

        def task_changed(sender, event):
            if (
                event.value == "running"
                and event.old_value != event.value
                and needs_desktop(sender)
            ):
                # 提交锁释放后仍由当前任务等待，不在配置事务内访问驱动。
                config_manager.on_commit(ensure_now)

        def settings_changed(sender, event):
            if event.value == event.old_value:
                return
            if is_remote_request():
                raise ReportableError(text("local"))
            if guard.output.screen and (event.field == "refresh" or desktop_busy()):
                raise ReportableError(text("blocked"))
            config_manager.on_commit(guard.schedule)

        self._subscriptions = (
            (TaskItem, task_changed, dict(group="info", field="status")),
            (VirtualDisplayTool, settings_changed, dict(group="display")),
        )
        for model, listener, filters in self._subscriptions:
            model.connect(listener, phase="runtime", **filters)
        guard.schedule()

    async def teardown_blockers(self) -> list[str]:
        if self.guard and (
            self.guard.lock.locked() or (self.guard.output.screen and desktop_busy())
        ):
            return [text("blocked")]
        return []

    async def _stop(self) -> None:
        for model, listener, filters in self._subscriptions:
            model.disconnect(listener, phase="runtime", **filters)
        self._subscriptions = ()
        if self.guard:
            await self.guard.stop()
            self.guard = None

    async def on_disable(self) -> None:
        await self._stop()

    async def on_teardown(self) -> None:
        await self._stop()

    async def on_fail_cleanup(self, during, lifecycle_context, exc) -> None:
        await self._stop()

    async def _action(self, action: str) -> dict:
        entry = self._entry()
        if self.guard is None or entry is None:
            raise HTTPException(409, text("unsupported"))
        if action != "probe" and entry.is_locked:
            raise HTTPException(409, text("blocked"))
        return asdict(await self.guard.tick(action=action))

    @plugin_route("/status", local_tool=True)
    async def status(self) -> dict:
        return await self._action("probe")

    @plugin_route("/check", methods=["POST"], local_tool=True)
    async def check(self) -> dict:
        return await self._action("check")

    @plugin_route("/detach", methods=["POST"], local_tool=True)
    async def detach(self) -> dict:
        return await self._action("detach")


PLUGIN = VirtualDisplayPlugin
