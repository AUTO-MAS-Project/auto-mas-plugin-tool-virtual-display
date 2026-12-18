"""只允许拆除本插件持有且可验证的虚拟屏。"""

import json
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import auto_mas_virtual_display
from auto_mas_virtual_display import driver


@pytest.fixture
def output(monkeypatch, tmp_path):
    native = SimpleNamespace(
        VirtualDisplay=Mock(
            side_effect=lambda mode: Mock(device="VDD", index=0, active=True)
        ),
        current_mode=Mock(return_value=(1920, 1080, 60)),
        remove_display_index=Mock(return_value=True),
    )
    monkeypatch.setattr(auto_mas_virtual_display, "windows", native, raising=False)
    monkeypatch.setattr(driver, "monitor_id", lambda device: "monitor-A")
    monkeypatch.setattr(
        driver,
        "display",
        SimpleNamespace(
            has_real_display=lambda: True,
            list_monitors=lambda: [SimpleNamespace(device="VDD")],
            real_display_devices=lambda: {"VDD"},
            can_host_client=lambda *_: True,
        ),
    )
    return driver.Output(tmp_path / "holding.json")


def test_check_reuses_held_screen_and_releases_temporary_on_error(output):
    output.attach(60)
    screen = output.screen
    assert output.check(60)
    assert not output.check(30)
    assert output.screen is screen
    screen.close.assert_not_called()
    output.close()
    screen.close.assert_called_once_with(lost=False)
    output.driver.current_mode.side_effect = OSError
    with pytest.raises(OSError):
        output.check(60)
    assert output.screen is None
    assert not output.state_file.exists()


def test_reused_device_is_not_removed(output, monkeypatch):
    output.attach(60)
    screen = output.screen
    monkeypatch.setattr(driver, "monitor_id", lambda device: "monitor-B")
    output.close()
    screen.close.assert_called_once_with(lost=True)
    output.driver.remove_display_index.assert_not_called()


def test_recover_checks_owner_and_keeps_record_on_failure(output, monkeypatch):
    output.attach(60)
    path = output.state_file
    restarted = driver.Output(path)
    with pytest.raises(driver.VddError):
        restarted.recover()
    monkeypatch.setattr(
        driver,
        "psutil",
        SimpleNamespace(
            pid_exists=lambda _: False,
            boot_time=lambda: json.loads(path.read_text())["boot"],
        ),
    )
    monkeypatch.setattr(driver, "monitor_id", lambda device: "different")
    with pytest.raises(driver.VddError):
        restarted.recover()
    output.driver.remove_display_index.assert_not_called()
    monkeypatch.setattr(driver, "monitor_id", lambda device: "monitor-A")
    remove = output.driver.remove_display_index
    remove.return_value = False
    with pytest.raises(driver.VddError):
        restarted.recover()
    assert path.exists()
    remove.return_value = True
    restarted.recover()
    remove.assert_called_with(0)
    assert not path.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows 驱动接口")
@pytest.mark.parametrize("lost", [True, False])
def test_heartbeat_stops_before_native_release(monkeypatch, lost):
    from auto_mas_virtual_display import windows

    heartbeat = threading.Event()
    removed = []
    screen = windows.VirtualDisplay()

    def ioctl(handle, code, data=b""):
        if code == windows.VDD_IOCTL_ADD:
            return 0x102
        if code == windows.VDD_IOCTL_REMOVE:
            assert not screen.active
            removed.append(data)
        if (
            code == windows.VDD_IOCTL_UPDATE
            and threading.current_thread() != threading.main_thread()
        ):
            heartbeat.set()
        return 0

    kernel = Mock()
    monkeypatch.setattr(windows, "_kernel32", kernel)
    monkeypatch.setattr(windows, "_find_device_path", lambda: "test")
    monkeypatch.setattr(windows, "_open_device", lambda _: 123)
    monkeypatch.setattr(windows, "_ioctl", ioctl)
    monkeypatch.setattr(windows, "apply_mode", lambda *args: False)
    monkeypatch.setattr(windows, "monitor_id", lambda _: "DISPLAY#PSCCDD0#test")
    monkeypatch.setattr(windows, "VDD_SETTLE_SECONDS", 0)
    monkeypatch.setattr(
        driver.display, "real_display_devices", Mock(side_effect=[set(), {"VDD"}])
    )
    try:
        screen.open()
        assert heartbeat.wait(2)
    finally:
        screen.close(lost=lost)
    assert not screen.active
    assert removed == ([] if lost else [b"\x01\x02"])
    kernel.CloseHandle.assert_called_once_with(123)
