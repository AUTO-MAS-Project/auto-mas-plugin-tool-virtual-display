"""主桌面守卫。所有拓扑变更共用一把锁，驱动操作结束后才传播取消。"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from auto_mas_core import BackgroundTaskGroup, TaskMode, config_manager
from auto_mas_core.host.core import TaskManager
from auto_mas_core.host.utils import display, get_logger, power
from auto_mas_core.services import run_in_worker

from .driver import Output, VddStatus
from .prompt import DetachPrompt

if TYPE_CHECKING:
    from .plugin import VirtualDisplayTool

logger = get_logger("虚拟显示器")
POLL_SECONDS = 5
BACKOFF_SECONDS = 300


def desktop_busy() -> bool:
    """保守覆盖整轮队列，包括前后脚本和托管切换空档。"""
    try:
        for task in TaskManager.get_runtime_snapshot().tasks:
            if task.mode != TaskMode.AUTO_PROXY:
                continue
            execution = task.task.execution
            if execution.script_before or execution.script_after:
                return True
            if any(
                item.info.execution_session.kind == "main"
                for item in task.task.scripts.data.values()
            ):
                return True
        return False
    except Exception:
        logger.exception("无法确认主桌面占用，暂不自动拆屏")
        return True


@dataclass(frozen=True)
class Status:
    driver: str = "pending"
    device: str = ""
    mode: str = ""
    waiting: bool = False
    error: str = ""
    result: str = ""


class DesktopGuard:
    def __init__(
        self,
        output: Output,
        entry: Callable[[], VirtualDisplayTool | None],
        tasks: BackgroundTaskGroup,
        text: Callable[[str], str],
    ):
        self.output = output
        self.entry = entry
        self.tasks = tasks
        self.text = text
        self.lock = asyncio.Lock()
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="vdd")
        self._work = partial(run_in_worker, executor=self.executor)
        self.stopped = False
        self.timer: asyncio.TimerHandle | None = None
        self.prompt: DetachPrompt | None = None
        self.hold = None
        self.pending = None
        self.driver = "pending"
        self.error = ""
        self.result = ""
        self.retry_at = 0.0
        self.initialized = False

    def schedule(self, delay: float = 0) -> None:
        if self.stopped or self.tasks.closing:
            return
        if self.timer:
            self.timer.cancel()
        self.timer = asyncio.get_running_loop().call_later(delay, self._poll)

    def _poll(self) -> None:
        self.timer = None
        if self.stopped or self.tasks.closing:
            return
        # 长期驻留的任务会阻止宿主排空插件。只跟踪正在工作的这一轮。
        self.schedule(POLL_SECONDS)
        if not self.lock.locked():
            self.tasks.spawn(self.tick, retain_result=False)

    async def _close_prompt(self) -> None:
        if self.prompt:
            prompt, self.prompt = self.prompt, None
            await self._work(prompt.close)

    async def _release(self, *, lost: bool = False) -> None:
        await self._close_prompt()
        self.pending = None
        try:
            await self._work(lambda: self.output.close(lost=lost))
            self.error = ""
        finally:
            if self.hold:
                self.hold.release()
                self.hold = None

    async def stop(self) -> None:
        if self.stopped:
            return
        self.stopped = True
        if self.timer:
            self.timer.cancel()
            self.timer = None
        async with self.lock:
            try:
                await self._release()
            finally:
                self.executor.shutdown()

    async def _probe(self) -> None:
        result = await self._work(self.output.driver.probe)
        self.driver = result.status.value
        if result.status != VddStatus.OK:
            self.retry_at = time.monotonic() + BACKOFF_SECONDS

    def _publish(self, tool: VirtualDisplayTool) -> None:
        screen = self.output.screen
        if screen and (not self.hold or not self.hold.active):
            try:
                self.hold = power.hold_display("虚拟显示器")
            except Exception:
                logger.exception("无法保持显示器唤醒")
        mode = screen.applied_mode if screen else None
        status = Status(
            self.driver,
            screen.device if screen else "",
            f"{mode[0]} × {mode[1]} @ {mode[2]} Hz" if mode else "",
            bool(self.prompt and self.prompt.waiting),
            self.error,
            self.result,
        )
        if status != tool._status:
            tool._status = status
            config_manager.runtime_committed(tool)

    async def tick(self, *, immediate: bool = False, action: str = "") -> Status:
        async with self.lock:
            if self.stopped:
                return Status()
            tool = self.entry()
            if tool is None:
                return Status()
            try:
                if not self.initialized and action != "probe":
                    if not action and time.monotonic() < self.retry_at:
                        return tool._status
                    await self._work(self.output.recover)
                    self.initialized = True
                await self._inspect(tool, immediate, action)
            except Exception:
                self.error = "detachFailed" if action == "detach" else "error"
                if action == "check":
                    self.result = self.error
                self.retry_at = time.monotonic() + BACKOFF_SECONDS
                self.pending = None
                logger.exception("虚拟显示器操作失败，保留任务执行结果")
            finally:
                self._publish(tool)
            return tool._status

    async def _inspect(
        self, tool: VirtualDisplayTool, immediate: bool, action: str
    ) -> None:
        auto_attach, hz = tool.display.auto_attach, tool.hz
        screen = self.output.screen
        now = time.monotonic()
        if action == "detach":
            await self._release()
            self.result = "detached" if screen else "absent"
            self.error = ""
            return
        if action in {"check", "probe"}:
            await self._probe()
            if action == "check":
                self.result = ""
                self.error = ""
                if self.driver == "ready":
                    if not screen and desktop_busy():
                        self.result = "busy"
                    else:
                        passed = await self._work(lambda: self.output.check(hz))
                        self.result = "passed" if passed else "ineffective"
            if self.driver == "ready" and not self.error:
                self.retry_at = 0
            return
        if self.driver == "pending":
            await self._probe()
        if not auto_attach:
            if screen:
                await self._release()
            self.pending = None
            self.error = ""
            return
        if not screen:
            if now < self.retry_at:
                return
            if await self._work(display.has_real_display):
                self.pending = None
                if self.driver != "ready":
                    await self._probe()
                self.error = ""
                return
            if not immediate and not self._confirmed("attach"):
                return
            await self._probe()
            if self.driver != "ready" or self.stopped or not tool.display.auto_attach:
                return
            # 驱动握手期间可能有屏接回，再确认一次。
            if await self._work(display.has_real_display):
                return
            await self._work(lambda: self.output.attach(hz))
            self.error = (
                ""
                if self.output.screen.applied_mode == (1920, 1080, hz)
                else "modeFailed"
            )
            self.pending = None
            return

        devices = await self._work(display.real_display_devices)
        if screen.device not in devices or not await self._work(self.output.matches):
            if self._confirmed("lost"):
                # 设备消失后编号可能复用，只停心跳并关闭本地句柄。
                await self._release(lost=True)
            return
        if not screen.active:
            self.error = "heartbeatFailed"
        returned = frozenset(devices - {screen.device})
        if not returned:
            if self.prompt and self._confirmed("withdraw"):
                await self._close_prompt()
            elif not self.prompt:
                self.pending = None
            return

        if self.prompt and self.prompt.devices == returned and self.prompt.detach:
            await self._release()
            return
        busy = desktop_busy()
        if not self._confirmed((returned, busy)):
            return
        if not busy:
            await self._release()
        elif not self.prompt or self.prompt.devices != returned:
            await self._close_prompt()
            loop = asyncio.get_running_loop()
            self.prompt = DetachPrompt(
                returned, self.text, lambda: loop.call_soon_threadsafe(self.schedule)
            )

    def _confirmed(self, decision: object) -> bool:
        previous, self.pending = self.pending, decision
        return previous == decision
