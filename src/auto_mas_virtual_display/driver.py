"""驱动和本次进程所持显示器。所有操作由守卫串行提交给工作线程。"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import psutil
from auto_mas_core.host.utils import display


class VddStatus(StrEnum):
    OK = "ready"
    NOT_INSTALLED = "missing"
    ACCESS_DENIED = "denied"
    ERROR = "error"


@dataclass(frozen=True)
class VddProbeResult:
    status: VddStatus
    version: int | None = None
    detail: str = ""


class VddError(RuntimeError):
    pass


def monitor_id(device: str) -> str:
    import win32api

    return win32api.EnumDisplayDevices(device, 0, 1).DeviceID


class Output:
    def __init__(self, state_file: Path):
        from . import windows

        self.driver = windows
        self.state_file = state_file
        self._record: dict | None = None
        self.screen: windows.VirtualDisplay | None = None

    def recover(self) -> None:
        """仅处理同一开机周期中、原进程已退出且设备身份仍匹配的记录。"""
        path = self.state_file
        if not path.exists():
            return
        state = json.loads(path.read_text(encoding="utf-8"))
        pid, index, device = state["pid"], state["index"], state["device"]
        if not (
            type(pid) is int
            and pid > 0
            and type(index) is int
            and 0 <= index <= 65535
            and isinstance(device, str)
            and device
            and state["monitor"]
        ):
            raise VddError("无效的显示器归属记录")
        if abs(state["boot"] - psutil.boot_time()) > 2:
            path.unlink()
            return
        if psutil.pid_exists(pid) and self._record != state:
            raise VddError("另一进程仍持有显示器")
        if device not in display.real_display_devices():
            # 无法枚举到设备时，不向驱动发送按编号拆屏的请求。
            monitors = display.list_monitors()
            if not monitors or device in {monitor.device for monitor in monitors}:
                raise VddError("暂时无法确认遗留显示器身份")
            path.unlink()
            return
        if monitor_id(device) != state["monitor"]:
            raise VddError("原显示器编号已被其他设备使用")
        if not self.driver.remove_display_index(index):
            raise VddError("未能拆除上次遗留的虚拟屏")
        path.unlink()

    def attach(self, hz: int) -> None:
        if self.screen or self.state_file.exists():
            raise VddError("上次显示器尚未释放")
        screen = self.driver.VirtualDisplay(mode=(1920, 1080, hz))
        self.screen = screen
        try:
            screen.open()
            identity = monitor_id(screen.device)
            if not identity:
                raise VddError("无法确认虚拟显示器身份")
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            data = dict(
                index=screen.index,
                pid=os.getpid(),
                device=screen.device,
                monitor=identity,
                boot=psutil.boot_time(),
            )
            with self.state_file.open("x", encoding="utf-8") as stream:
                self._record = data
                json.dump(data, stream)
            if (
                not display.has_real_display()
                or not any(
                    monitor.device == screen.device
                    and display.can_host_client(monitor, 1280, 720)
                    for monitor in display.list_monitors()
                )
                or screen.device not in display.real_display_devices()
            ):
                raise VddError("挂载后没有可用的桌面输出")
        except BaseException:
            self.close()
            raise

    def matches(self) -> bool:
        return bool(
            self.screen
            and self._record
            and monitor_id(self.screen.device) == self._record["monitor"]
        )

    def close(self, *, lost: bool = False) -> None:
        screen = self.screen
        if screen is None:
            if self._record:
                self.recover()
                self._record = None
            return
        if self._record and not lost:
            try:
                lost = not self.matches()
            except Exception:
                # 无法核实身份时只释放本地资源，留下记录供下次启动核实。
                self.screen = None
                screen.close(lost=True)
                raise
        self.screen = None
        screen.close(lost=lost)
        if self._record:
            if (
                self.state_file.exists()
                and json.loads(self.state_file.read_text(encoding="utf-8"))
                == self._record
            ):
                self.state_file.unlink()
            self._record = None

    def check(self, hz: int) -> bool:
        """复用已经持有的屏，临时检测屏无论成功失败都要释放。"""
        temporary = self.screen is None
        if temporary:
            self.attach(hz)
        try:
            return bool(
                self.matches()
                and self.screen.active
                and self.screen.device in display.real_display_devices()
                and self.driver.current_mode(self.screen.device) == (1920, 1080, hz)
            )
        finally:
            if temporary:
                self.close()
