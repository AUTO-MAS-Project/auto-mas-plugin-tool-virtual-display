"""在恢复输出的实体屏上询问用户。默认保留，窗口销毁后不再处理旧答复。"""

import threading
from collections.abc import Callable

from auto_mas_core.host.utils import display, get_logger

logger = get_logger("虚拟显示器")


class DetachPrompt:
    def __init__(
        self,
        devices: frozenset[str],
        text: Callable[[str], str],
        wake: Callable[[], None],
    ):
        self.devices = devices
        self.detach = False
        self.waiting = True
        self._closed = threading.Event()
        self._hwnd = None
        labels = [
            text("prompt." + key) for key in ("title", "message", "later", "detach")
        ]
        self._thread = threading.Thread(
            target=self._show, args=(labels, wake), name="vdd-prompt", daemon=True
        )
        self._thread.start()

    def _show(self, labels: list[str], wake: Callable[[], None]) -> None:
        try:
            import win32con as c
            import win32gui as gui

            title, message, later, detach = labels
            style = c.WS_POPUP | c.WS_CAPTION | c.WS_SYSMENU | c.DS_SETFONT
            buttons = c.WS_VISIBLE | c.WS_TABSTOP | c.WS_CHILD
            template = [
                [
                    title,
                    (0, 0, 265, 85),
                    style,
                    c.WS_EX_TOPMOST,
                    (9, "Microsoft YaHei UI"),
                ],
                ["Static", message, -1, (10, 9, 245, 40), c.WS_CHILD | c.WS_VISIBLE],
                [
                    "Button",
                    later,
                    c.IDCANCEL,
                    (68, 56, 100, 19),
                    buttons | c.BS_DEFPUSHBUTTON,
                ],
                ["Button", detach, c.IDOK, (173, 56, 82, 19), buttons],
            ]

            def handler(hwnd, msg, wparam, lparam):
                if msg == c.WM_INITDIALOG:
                    self._hwnd = hwnd
                    if self._closed.is_set():
                        gui.EndDialog(hwnd, c.IDCANCEL)
                        return True
                    left, top, right, bottom = rect
                    x, y, w, h = gui.GetWindowRect(hwnd)
                    gui.SetWindowPos(
                        hwnd,
                        c.HWND_TOPMOST,
                        max(left, right - (w - x) - 20),
                        max(top, bottom - (h - y) - 20),
                        0,
                        0,
                        c.SWP_NOSIZE | c.SWP_NOACTIVATE,
                    )
                    return True
                if msg == c.WM_CLOSE:
                    gui.EndDialog(hwnd, c.IDCANCEL)
                    return True
                if msg == c.WM_COMMAND and wparam & 0xFFFF in (c.IDOK, c.IDCANCEL):
                    gui.EndDialog(hwnd, wparam & 0xFFFF)
                    return True
                return False

            with display.per_monitor_dpi():
                rect = next(
                    m.work for m in display.list_monitors() if m.device in self.devices
                )
                result = gui.DialogBoxIndirect(0, template, 0, handler)
            self.detach = result == c.IDOK
        except Exception:
            logger.exception("无法打开虚拟屏拆除提示，保留到任务结束")
        finally:
            self.waiting = False
            self._hwnd = None
            if not self._closed.is_set():
                wake()

    def close(self) -> None:
        import win32con
        import win32gui

        self._closed.set()
        hwnd = self._hwnd
        if hwnd and win32gui.IsWindow(hwnd):
            try:
                win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
            except win32gui.error:
                logger.debug("虚拟屏提示窗口已关闭")
        self._thread.join(timeout=2)
