"""只替换驱动、显示拓扑与本机窗口，不接触测试机的实际显示设备。"""

import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import pytest_asyncio
from auto_mas_core import TaskMode, config_manager
from auto_mas_core.host.models_task import TaskItem, TaskScriptItem

from auto_mas_virtual_display import guard, plugin
from auto_mas_virtual_display.driver import VddProbeResult, VddStatus


class FakeOutput:
    def __init__(self):
        self.screen = None
        self.calls = []
        self.devices = set()
        self.driver = SimpleNamespace(probe=lambda: VddProbeResult(VddStatus.OK))

    def recover(self):
        self.calls.append("recover")

    def attach(self, hz):
        self.calls.append(hz)
        self.devices.add("VDD")
        self.screen = SimpleNamespace(
            device="VDD", applied_mode=(1920, 1080, hz), active=True
        )

    def matches(self):
        return True

    def close(self, *, lost):
        if self.screen:
            self.calls.append("lost" if lost else "close")
            self.screen = None
            self.devices.discard("VDD")

    def check(self, hz):
        self.calls.append("check")
        return True


@pytest_asyncio.fixture
async def rig(monkeypatch):
    output = FakeOutput()
    tool = plugin.VirtualDisplayTool.build(
        payload={"display": {"auto_attach": True, "refresh": "30 Hz"}}
    )
    await tool.activate()
    hold = Mock(active=True)
    monkeypatch.setattr(guard, "power", SimpleNamespace(hold_display=lambda _: hold))
    monkeypatch.setattr(
        guard,
        "display",
        SimpleNamespace(
            has_real_display=lambda: bool(output.devices),
            real_display_devices=lambda: output.devices.copy(),
        ),
    )
    monkeypatch.setattr(
        guard,
        "DetachPrompt",
        lambda devices, *args: SimpleNamespace(
            devices=devices, waiting=True, detach=False, close=Mock()
        ),
    )
    monkeypatch.setattr(guard, "desktop_busy", lambda: True)
    monkeypatch.setattr(plugin, "desktop_busy", lambda: True)
    service = guard.DesktopGuard(
        output, lambda: tool, SimpleNamespace(closing=False), str
    )
    return service, output, hold


@pytest.mark.asyncio
@pytest.mark.parametrize("confirm", [True, False])
async def test_guard_waits_for_confirmation_or_idle(rig, monkeypatch, confirm):
    service, output, hold = rig
    try:
        await service.tick(action="probe")
        assert not output.calls
        await service.tick()
        assert not output.screen
        await service.tick()
        assert output.calls == ["recover", 30]
        output.devices.add("real")
        await service.tick()
        assert service.prompt is None
        assert (await service.tick()).waiting
        prompt = service.prompt
        assert output.screen
        if confirm:
            prompt.detach = True
        else:
            monkeypatch.setattr(guard, "desktop_busy", lambda: False)
            await service.tick()
            assert output.screen
        await service.tick()
        assert output.calls[-1] == "close"
        prompt.close.assert_called_once()
        hold.release.assert_called_once()
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_external_loss_and_temporary_check(rig):
    service, output, hold = rig
    try:
        assert (await service.tick(action="check")).result == "busy"
        assert output.calls == ["recover"]
        await service.tick(immediate=True)
        assert (await service.tick(action="check")).result == "passed"
        assert (await service.tick(action="probe")).result == "passed"
        output.devices.clear()
        await service.tick()
        assert output.screen
        await service.tick()
        assert output.calls[-1] == "lost"
        hold.release.assert_called_once()
    finally:
        await service.stop()


@pytest.mark.asyncio
async def test_shutdown_waits_for_cancelled_native_attach(rig):
    service, output, hold = rig
    started = asyncio.Event()
    resume = threading.Event()
    loop = asyncio.get_running_loop()
    attach = output.attach

    def slow(hz):
        loop.call_soon_threadsafe(started.set)
        assert resume.wait(5)
        attach(hz)

    output.attach = slow
    task = asyncio.create_task(service.tick(immediate=True))
    try:
        await asyncio.wait_for(started.wait(), 2)
        task.cancel()
        shutdown = asyncio.create_task(service.stop())
        await asyncio.sleep(0)
        assert not shutdown.done()
    finally:
        resume.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    await shutdown
    assert output.calls == ["recover", 30, "close"]
    hold.release.assert_called_once()


@pytest.mark.asyncio
async def test_task_waits_outside_transaction_and_listener_disconnects(
    rig, monkeypatch
):
    service, output, _ = rig
    instance = plugin.VirtualDisplayPlugin()
    instance.bind_background_tasks(service.tasks)
    monkeypatch.setattr(instance, "_entry", service.entry)
    monkeypatch.setattr(plugin, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(plugin, "Output", lambda _: output)
    monkeypatch.setattr(plugin, "DesktopGuard", lambda *args: service)
    monkeypatch.setattr(service, "schedule", lambda: None)
    attach = output.attach

    def checked(hz):
        assert not config_manager.in_transaction
        attach(hz)

    output.attach = checked

    async def start(mode, session=None):
        task = TaskItem.build(
            payload={
                "info": {"mode": mode},
                "execution": {} if session else {"script_before": "setup"},
            }
        )
        await task.activate()
        if session:
            task.scripts.add(
                TaskScriptItem,
                payload={"info": {"execution_session": {"kind": session}}},
            )
            await task.scripts.commit()
        await task.set_state(status="running")

    await instance.on_enable()
    try:
        await start(TaskMode.SCRIPT_VIEW)
        await start(TaskMode.AUTO_PROXY, "child_session")
        assert not output.calls
        await start(TaskMode.AUTO_PROXY, "main")
        assert output.calls == ["recover", 30]
        assert await instance.teardown_blockers()
    finally:
        await instance.on_disable()
    await start(TaskMode.AUTO_PROXY)
    assert output.calls == ["recover", 30, "close"]
