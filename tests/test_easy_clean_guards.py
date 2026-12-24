"""End-to-end Easy Clean checks with a simulated GATT peer."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from custom_components.melitta_barista import _ble_commands
from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.const import MachineProcess
from custom_components.melitta_barista.panel_api import _load_ui_strings
from custom_components.melitta_barista.protocol import EugsterProtocol

READY = bytes.fromhex("0002000000000000")
PROMPT = bytes.fromhex("0011001e00000000")
WATER = bytes.fromhex("0011001e00040000")
CLEANING = bytes.fromhex("0011001f00000000")


class Peer:
    """Exercise the HX decoder, callbacks and HY guards with a simulated transport."""

    def __init__(self, monkeypatch, *, enabled=True):
        self.now = 0.0
        self.delay = 0.0
        self.polls = [[PROMPT], [CLEANING]]
        self.sent = []
        self.pending = bytearray()
        self.c = MelittaBleClient("AA:BB:CC:DD:EE:FF", auto_confirm_easy_clean=enabled, auto_confirm_prompts=True)
        self.c._connected = True
        self.c._auto_reconnect = False
        self.c._client = MagicMock(is_connected=True, write_gatt_char=self.write)
        self.c._protocol.set_status_callback(self.c._on_status)
        self.status(READY)
        monkeypatch.setattr(_ble_commands, "EASY_CLEAN_POLL_S", 0)
        monkeypatch.setattr(_ble_commands, "time", SimpleNamespace(monotonic=lambda: self.now))

    def status(self, value):
        """Inject a decoded HX payload through the normal dispatch path."""
        self.c._protocol._dispatch_frame("HX", value)

    async def write(self, char, data, response):
        """Accept HE, HZ, HX and HY and emit the selected notification sequence."""
        self.pending.extend(data)
        if len(data) == 20:
            return
        command = self.pending[1:3].decode("ascii")
        self.pending.clear()
        self.sent.append((command, self.c._status.process.name, self.c._status.manipulation.name, self.now))
        if command == "HX":
            self.now += self.delay
            for value in self.polls.pop(0):
                self.status(value)
        else:
            assert command in ("HE", "HY", "HZ")
            self.c._protocol._dispatch_frame("A", b"")

    async def finish(self):
        """Wait for the background task and report every HY with its actual context."""
        task = self.c._easy_clean_task
        if task is not None:
            await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 2)
            if not task.cancelled():
                task.result()
        return [row for row in self.sent if row[0] == "HY"]


async def test_valid_prompt_control(monkeypatch):
    """An authorized prompt results in one HY."""
    p = Peer(monkeypatch)
    assert await p.c.start_easy_clean()
    assert await p.finish() == [("HY", "EASY_CLEAN", "EASY_CLEAN_CONFIRM", 0.0)]


@pytest.mark.parametrize("newer", [WATER, CLEANING, READY], ids=["water", "cleaning", "ready"])
async def test_newer_hx_vetoes_hy(monkeypatch, newer):
    """Two callbacks complete before the poll coroutine resumes."""
    p = Peer(monkeypatch)
    p.polls[0].append(newer)
    assert await p.c.start_easy_clean()
    assert await p.finish() == []


async def test_opt_out(monkeypatch):
    """Automatic confirmations require opt-in per BRAND_PROFILE_SPEC."""
    p = Peer(monkeypatch, enabled=False)
    assert await p.c.start_easy_clean()
    assert await p.finish() == []


async def test_deadline_crossed_in_poll(monkeypatch):
    """A poll starts inside the window and completes after it."""
    p = Peer(monkeypatch)
    p.delay = 1.0
    assert await p.c.start_easy_clean()
    await asyncio.sleep(0)
    p.now = 59.5
    assert await p.finish() == []


async def test_acknowledged_cancel_revokes_task(monkeypatch):
    """Cancel in HA, observe ready, then start a different cycle at the machine."""
    p = Peer(monkeypatch)
    assert await p.c.start_easy_clean()
    p.status(PROMPT)
    assert await p.c.cancel_process(MachineProcess.EASY_CLEAN)
    p.status(READY)
    p.status(PROMPT)
    assert await p.finish() == []


async def test_replaced_connection_is_not_polled(monkeypatch):
    """A sleeping task belongs to the old connection only."""
    p = Peer(monkeypatch)
    assert await p.c.start_easy_clean()
    await asyncio.sleep(0)
    p.c._client = MagicMock(is_connected=True, write_gatt_char=p.write)
    p.c._protocol = EugsterProtocol()
    p.c._protocol.set_status_callback(p.c._on_status)
    assert await p.finish() == []
    assert [row[0] for row in p.sent] == ["HE"]


def test_russian_prompt_is_localized():
    """The Russian prompt must not fall through to English."""
    key = "status.manipulation.EASY_CLEAN_CONFIRM"
    assert _load_ui_strings("ru")[1][key] != _load_ui_strings("en")[1][key]



@pytest.mark.parametrize("brand", ["melitta", "nivona"])
async def test_melitta_only_option_defaults_off(hass, brand):
    """The soft-prompt option never opts the user in to Easy Clean."""
    from custom_components.melitta_barista.config_flow import MelittaOptionsFlow
    from custom_components.melitta_barista.const import CONF_AUTO_CONFIRM_EASY_CLEAN, CONF_BRAND

    entry = SimpleNamespace(data={CONF_BRAND: brand}, options={"auto_confirm_prompts": True})
    flow = MelittaOptionsFlow(entry)
    flow.hass = hass
    form = await flow.async_step_basic()
    values = form["data_schema"]({})
    if brand == "nivona":
        assert CONF_AUTO_CONFIRM_EASY_CLEAN not in values
        return
    assert values[CONF_AUTO_CONFIRM_EASY_CLEAN] is False
    values[CONF_AUTO_CONFIRM_EASY_CLEAN] = True
    result = await flow.async_step_basic(values)
    assert result["data"][CONF_AUTO_CONFIRM_EASY_CLEAN] is True


async def test_subsequent_manual_cycle_not_covered(monkeypatch):
    """An unsolicited transition out of the cycle revokes it between polls."""
    p = Peer(monkeypatch)
    assert await p.c.start_easy_clean()
    p.status(PROMPT)
    assert p.c.easy_clean_auto_confirm_pending
    p.status(READY)
    p.status(PROMPT)
    assert not p.c.easy_clean_auto_confirm_pending
    assert await p.finish() == []


@pytest.mark.parametrize("lock", ["_write_lock", "_lock"])
async def test_revoke_permission_at_either_lock(monkeypatch, lock):
    """Disabling and re-enabling the option must not restore a queued HY."""
    p = Peer(monkeypatch)
    reached = asyncio.Event()
    guard_lock = p.c._write_lock if lock == "_write_lock" else p.c._protocol._lock
    original = p.c._send_prompt

    async def hold(**kw):
        await guard_lock.acquire()
        reached.set()
        return await original(**kw)

    p.c._send_prompt = hold
    assert await p.c.start_easy_clean()
    await asyncio.wait_for(reached.wait(), timeout=1)
    p.c.set_auto_confirm_easy_clean(False)
    p.c.set_auto_confirm_easy_clean(True)
    guard_lock.release()
    assert await p.finish() == []


async def test_stale_notification_cannot_enter_new_protocol(monkeypatch):
    """A retained callback from a previous subscription cannot change live status."""
    from unittest.mock import AsyncMock

    p = Peer(monkeypatch)
    old = p.c._client
    old.start_notify = AsyncMock()
    await p.c._start_notify(old)
    callback = old.start_notify.await_args.args[1]
    wire = bytearray(p.c._protocol.build_frame("HX", PROMPT))
    p.c._client = MagicMock(is_connected=True)
    callback(1, wire)
    assert p.c._status.is_ready


async def test_distinct_oks_need_fresh_hx(monkeypatch):
    """Two wire-identical prompts need two polls, with no third confirmation."""
    p = Peer(monkeypatch)
    p.polls = [[PROMPT]] * 3
    assert await p.c.start_easy_clean()
    assert len(await p.finish()) == 2
    assert [row[0] for row in p.sent] == ["HE", "HX", "HY", "HX", "HY"]
    assert not p.c.easy_clean_auto_confirm_pending


async def test_only_one_ok_on_manual_takeover(monkeypatch):
    """A manual confirmation revokes the outstanding automatic grant."""
    p = Peer(monkeypatch)
    assert await p.c.start_easy_clean()
    p.status(PROMPT)
    assert await p.c.confirm_prompt()
    assert len(await p.finish()) == 1
    assert [row[0] for row in p.sent] == ["HE", "HY"]


@pytest.mark.parametrize("raw", ["0011001e01000000", "0011001e00000001", "0011001e00800000"])
async def test_no_hy_for_conflicting_status(monkeypatch, raw):
    """Extra info, nonzero progress or a nonzero wire action prevent remote OK."""
    p = Peer(monkeypatch)
    p.polls = [[bytes.fromhex(raw)]]
    assert await p.c.start_easy_clean()
    assert await p.finish() == []


async def test_disconnect_while_waiting(monkeypatch):
    """An intentional unload cancels and joins the pending task."""
    from unittest.mock import AsyncMock

    p = Peer(monkeypatch)
    p.c._client.stop_notify = AsyncMock()
    p.c._client.disconnect = AsyncMock()
    assert await p.c.start_easy_clean()
    task = p.c._easy_clean_task
    await p.c.disconnect()
    assert task.done()
    assert p.c._easy_clean_run is None
    assert [row[0] for row in p.sent] == ["HE"]


async def test_no_start_on_replacement_connection(monkeypatch):
    """A pending start must not be written to a replacement client."""
    p = Peer(monkeypatch)
    async with p.c._write_lock:
        start = asyncio.create_task(p.c.start_easy_clean())
        await asyncio.sleep(0)
        p.c._client = MagicMock(is_connected=True, write_gatt_char=p.write)
    assert not await start
    assert not p.sent
    assert not p.c.easy_clean_auto_confirm_pending
