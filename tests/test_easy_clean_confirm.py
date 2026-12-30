"""Easy Clean confirmation prompt (process 17 / sub-process 30)."""

from __future__ import annotations

import asyncio
import logging
from unittest.mock import AsyncMock, MagicMock

import pytest
from bleak.exc import BleakError

from custom_components.melitta_barista import _ble_commands
from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.brands.melitta import MelittaProfile
from custom_components.melitta_barista.const import (
    PROMPT_MANIPULATIONS,
    SOFT_AUTO_CONFIRM_MANIPULATIONS,
    MachineProcess,
    Manipulation,
)
from custom_components.melitta_barista.lifecycle import (
    EVENT_PROMPT_CLEARED,
    EVENT_PROMPT_RAISED,
    LifecycleDetector,
)
from custom_components.melitta_barista.protocol import EugsterProtocol, MachineStatus
from custom_components.melitta_barista.sensor import MANIPULATION_LABELS


def _parse(hexstr):
    return MelittaProfile().parse_status("barista_ts", bytes.fromhex(hexstr))


def test_easy_clean_sub30_is_prompt():
    s = _parse("0011001e00000000")
    assert s.process == MachineProcess.EASY_CLEAN
    assert s.manipulation == Manipulation.EASY_CLEAN_CONFIRM


def test_easy_clean_sub31_is_no_prompt():
    assert _parse("0011001f00000000").manipulation == Manipulation.NONE


def test_wire_manipulation_wins():
    assert _parse("0011001e00040000").manipulation == Manipulation.FILL_WATER


def test_sub30_outside_easy_clean_is_no_prompt():
    assert _parse("0002001e00000000").manipulation == Manipulation.NONE


def test_short_payload_is_safe():
    assert _parse("0011").manipulation == Manipulation.NONE


def test_prompt_lists():
    assert Manipulation.EASY_CLEAN_CONFIRM in PROMPT_MANIPULATIONS
    assert Manipulation.EASY_CLEAN_CONFIRM not in SOFT_AUTO_CONFIRM_MANIPULATIONS


def test_every_manipulation_has_a_sensor_label():
    assert set(MANIPULATION_LABELS) == set(Manipulation)
    assert MANIPULATION_LABELS[Manipulation.EASY_CLEAN_CONFIRM] == "Easy Clean Confirmation"


def test_repeated_prompt_raises_and_clears_once():
    detector = LifecycleDetector()
    events = []
    for status, now in [
        (MachineStatus(process=MachineProcess.READY), 100.0),
        (MachineStatus(process=MachineProcess.EASY_CLEAN, manipulation=Manipulation.EASY_CLEAN_CONFIRM), 101.0),
        (MachineStatus(process=MachineProcess.EASY_CLEAN, manipulation=Manipulation.EASY_CLEAN_CONFIRM), 102.0),
        (MachineStatus(process=MachineProcess.EASY_CLEAN), 103.0),
    ]:
        events += detector.feed(status, now=now)
    prompt_types = [e.type for e in events if e.type in (EVENT_PROMPT_RAISED, EVENT_PROMPT_CLEARED)]
    assert prompt_types == [EVENT_PROMPT_RAISED, EVENT_PROMPT_CLEARED]


# ── Auto-confirm after a start from Home Assistant ──────────────────

_READY = MachineStatus(process=MachineProcess.READY)
_PROMPT = MachineStatus(
    process=MachineProcess.EASY_CLEAN, manipulation=Manipulation.EASY_CLEAN_CONFIRM)
_CLEANING = MachineStatus(
    process=MachineProcess.EASY_CLEAN, manipulation=Manipulation.NONE)
_WATER = MachineStatus(
    process=MachineProcess.EASY_CLEAN, manipulation=Manipulation.FILL_WATER)


def _poll(client, statuses):
    """Feed the same status to the client callback and the pending HX request."""
    queue = list(statuses)
    calls = []

    async def poll_status(write):
        calls.append(1)
        if not queue:
            raise AssertionError("poll list exhausted")
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        if item is not None:
            client._on_status(item)
        return item

    client._protocol.read_status = poll_status
    return calls


class TestEasyCleanAutoConfirm:
    @pytest.fixture
    def easy_client(self, monkeypatch):
        client = MelittaBleClient("AA:BB:CC:DD:EE:FF", auto_confirm_easy_clean=True)
        client._connected = True
        client._client = MagicMock(is_connected=True)
        client._auto_reconnect = False
        client._brew_lock = asyncio.Lock()
        client._protocol = MagicMock()
        client._start_verified_maintenance = AsyncMock(return_value=True)
        client._send_prompt = AsyncMock(return_value=True)
        client._on_status(_READY)
        monkeypatch.setattr(_ble_commands, "EASY_CLEAN_POLL_S", 0)
        return client

    async def _run(self, client):
        assert await client.start_easy_clean() is True
        if client._easy_clean_task is not None:
            await client._easy_clean_task

    async def test_two_prompts_get_two_oks(self, easy_client):
        _poll(easy_client, [_PROMPT, _PROMPT, _CLEANING])
        await self._run(easy_client)
        assert easy_client._send_prompt.await_count == 2
        for call in easy_client._send_prompt.await_args_list:
            assert call.kwargs["retries"] == 1
            assert call.kwargs["run"].accepted

    async def test_waits_for_entry(self, easy_client):
        _poll(easy_client, [_READY, _READY, _PROMPT, _CLEANING])
        await self._run(easy_client)
        assert easy_client._send_prompt.await_count == 1

    async def test_cleaning_ends_without_ok(self, easy_client):
        calls = _poll(easy_client, [_CLEANING])
        await self._run(easy_client)
        assert easy_client._send_prompt.await_count == 0
        assert len(calls) == 1

    async def test_other_prompt_revokes_permission(self, easy_client):
        _poll(easy_client, [_WATER, _WATER, _PROMPT, _CLEANING])
        await self._run(easy_client)
        assert easy_client._send_prompt.await_count == 0

    async def test_poll_timeout_ends_confirmation(self, easy_client):
        _poll(easy_client, [None, _PROMPT, _CLEANING])
        await self._run(easy_client)
        assert easy_client._send_prompt.await_count == 0

    async def test_leaving_easy_clean_ends(self, easy_client):
        calls = _poll(easy_client, [_PROMPT, _READY])
        await self._run(easy_client)
        assert easy_client._send_prompt.await_count == 1
        assert len(calls) == 2

    async def test_at_most_two_attempts(self, easy_client):
        calls = _poll(easy_client, [_PROMPT] * 5)
        await self._run(easy_client)
        assert easy_client._send_prompt.await_count == 2
        assert len(calls) == 2

    async def test_unacknowledged_ok_stops_confirmation(self, easy_client, caplog):
        easy_client._send_prompt = AsyncMock(return_value=False)
        _poll(easy_client, [_PROMPT] * 5)
        with caplog.at_level(logging.WARNING, logger="melitta_barista"):
            await self._run(easy_client)
        assert easy_client._send_prompt.await_count == 1
        assert "not acknowledged" in caplog.text

    async def test_window_ends_loop(self, easy_client, monkeypatch):
        monkeypatch.setattr(_ble_commands, "EASY_CLEAN_CONFIRM_WINDOW_S", 0)
        calls = _poll(easy_client, [])
        await self._run(easy_client)
        assert calls == []
        assert easy_client._send_prompt.await_count == 0

    async def test_connection_change_ends_loop(self, easy_client):
        polls = []

        async def poll_status(write):
            polls.append(1)
            easy_client._client = MagicMock()
            return _PROMPT

        easy_client._protocol.read_status = poll_status
        assert await easy_client.start_easy_clean() is True
        await easy_client._easy_clean_task
        assert easy_client._send_prompt.await_count == 0
        assert len(polls) == 1

    async def test_disconnect_ends_loop(self, easy_client):
        polls = []

        async def poll_status(write):
            polls.append(1)
            easy_client._connected = False
            return _PROMPT

        sent = []

        async def confirm_prompt(**kwargs):
            # Like the real one: nothing is written while disconnected.
            if easy_client.connected:
                sent.append(kwargs)
            return easy_client.connected

        easy_client._protocol.read_status = poll_status
        easy_client._send_prompt = confirm_prompt
        assert await easy_client.start_easy_clean() is True
        await easy_client._easy_clean_task
        assert sent == []
        assert len(polls) == 1

    async def test_start_on_changed_connection_starts_no_task(self, easy_client):
        async def start(process):
            easy_client._client = MagicMock()
            return True

        easy_client._start_verified_maintenance = start
        assert await easy_client.start_easy_clean() is True
        assert easy_client._easy_clean_task is None

    async def test_ble_error_ends_quietly(self, easy_client, caplog):
        _poll(easy_client, [BleakError("boom")])
        with caplog.at_level(logging.WARNING, logger="melitta_barista"):
            await self._run(easy_client)
        assert "Easy Clean auto-confirm stopped" in caplog.text

    async def test_no_task_when_already_running(self, easy_client):
        easy_client._on_status(_PROMPT)
        assert await easy_client.start_easy_clean() is False
        easy_client._start_verified_maintenance.assert_not_awaited()
        assert easy_client._easy_clean_task is None
        assert easy_client._send_prompt.await_count == 0

    async def test_no_task_when_start_fails(self, easy_client):
        easy_client._start_verified_maintenance = AsyncMock(return_value=False)
        assert await easy_client.start_easy_clean() is False
        assert easy_client._easy_clean_task is None

    async def test_second_start_keeps_running_task(self, easy_client):
        gate = asyncio.Event()

        async def poll_status(write):
            await gate.wait()
            return _CLEANING

        easy_client._protocol.read_status = poll_status
        assert await easy_client.start_easy_clean() is True
        first = easy_client._easy_clean_task
        assert first is not None
        assert await easy_client.start_easy_clean() is False
        easy_client._start_verified_maintenance.assert_awaited_once()
        assert easy_client._easy_clean_task is first
        gate.set()
        await first

    async def test_prompt_counts_as_handled_until_the_machine_moves_on(self, easy_client):
        """The machine repeats the prompt for seconds after the second OK."""
        _poll(easy_client, [_PROMPT, _PROMPT])
        assert easy_client.easy_clean_auto_confirming is False
        await self._run(easy_client)
        assert easy_client.easy_clean_auto_confirm_pending is False
        assert easy_client.easy_clean_auto_confirming is True
        easy_client._on_status(_PROMPT)
        assert easy_client.easy_clean_auto_confirming is True
        easy_client._on_status(_CLEANING)
        assert easy_client.easy_clean_auto_confirming is False
        # A prompt after the rinse began is a new one and needs the user.
        easy_client._on_status(_PROMPT)
        assert easy_client.easy_clean_auto_confirming is False

    @pytest.mark.parametrize("event", ["new_prompt", "opt_out", "manual"])
    async def test_second_ack_cannot_hide_a_later_prompt(self, easy_client, event):
        _poll(easy_client, [_PROMPT, _PROMPT])

        async def send(**kwargs):
            if easy_client._send_prompt.await_count == 2:
                if event == "new_prompt":
                    easy_client._on_status(_CLEANING)
                    easy_client._on_status(_PROMPT)
                elif event == "manual":
                    await easy_client.confirm_prompt()
                else:
                    easy_client.set_auto_confirm_easy_clean(False)
            return True

        easy_client._send_prompt.side_effect = send
        await self._run(easy_client)
        assert not easy_client.easy_clean_auto_confirming

    @pytest.mark.parametrize("event", ["expire", "failed", "manual", "opt_out", "disconnect"])
    async def test_state_refresh_without_another_hx(self, easy_client, event, hass, monkeypatch):
        from custom_components.melitta_barista.sensor import MelittaStateSensor

        sensor = MelittaStateSensor(easy_client, MagicMock(), "Machine")
        sensor.hass = hass
        sensor.entity_id = "sensor.test_coffee_state"
        await sensor.async_added_to_hass()
        try:
            if event == "expire":
                monkeypatch.setattr(_ble_commands, "EASY_CLEAN_SETTLE_S", 0.02)
            if event == "failed":
                easy_client._send_prompt.return_value = False
            polls = _poll(easy_client, [_PROMPT, _PROMPT])
            await self._run(easy_client)
            def attributes():
                return hass.states.get(sensor.entity_id).attributes
            if event != "failed":
                assert attributes()["auto_confirming"] is True
            if event == "expire":
                await asyncio.sleep(0.04)
            elif event == "manual":
                await easy_client.confirm_prompt()
            elif event == "opt_out":
                easy_client.set_auto_confirm_easy_clean(False)
            elif event == "disconnect":
                easy_client._stop_easy_clean()
            assert attributes()["auto_confirming"] is False
            assert attributes()["awaiting_confirmation"] is True
            assert len(polls) == (1 if event == "failed" else 2)
        finally:
            await sensor.async_will_remove_from_hass()

    async def test_handled_prompt_expires(self, easy_client, monkeypatch):
        monkeypatch.setattr(_ble_commands, "EASY_CLEAN_SETTLE_S", 0)
        _poll(easy_client, [_PROMPT, _PROMPT])
        await self._run(easy_client)
        assert easy_client.easy_clean_auto_confirming is False

    async def test_failed_ok_leaves_the_prompt_to_the_user(self, easy_client):
        easy_client._send_prompt = AsyncMock(return_value=False)
        _poll(easy_client, [_PROMPT])
        await self._run(easy_client)
        assert easy_client.easy_clean_auto_confirming is False

    async def test_reconnect_drops_the_handled_state(self, easy_client):
        _poll(easy_client, [_PROMPT, _PROMPT])
        await self._run(easy_client)
        easy_client._client = MagicMock(is_connected=True)
        easy_client._on_status(_PROMPT)
        assert easy_client.easy_clean_auto_confirming is False

    async def test_start_on_the_machine_is_not_handled(self, easy_client):
        easy_client._on_status(_PROMPT)
        assert easy_client.easy_clean_auto_confirming is False

    async def test_client_confirm_prompt_passes_retries(self, easy_client):
        del easy_client._send_prompt
        easy_client._on_status(_PROMPT)
        easy_client._protocol.confirm_prompt = AsyncMock(return_value=True)
        assert await easy_client.confirm_prompt(retries=1) is True
        assert easy_client._protocol.confirm_prompt.await_args.kwargs["retries"] == 1
        easy_client._on_status(_WATER)
        await easy_client.confirm_prompt()
        assert easy_client._protocol.confirm_prompt.await_args.kwargs["retries"] == 2


async def test_protocol_confirm_prompt_passes_retries():
    p = EugsterProtocol(brand=MelittaProfile())
    p.send_and_wait_ack = AsyncMock(return_value=True)
    write = AsyncMock()
    await p.confirm_prompt(write, retries=1)
    assert p.send_and_wait_ack.await_args.kwargs["retries"] == 1
    await p.confirm_prompt(write)
    assert p.send_and_wait_ack.await_args.kwargs["retries"] == 2
