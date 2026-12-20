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
    """Feed ``statuses`` to poll_status; return the list of calls."""
    queue = list(statuses)
    calls = []

    async def poll_status():
        calls.append(1)
        if not queue:
            raise AssertionError("poll list exhausted")
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    client.poll_status = poll_status
    return calls


class TestEasyCleanAutoConfirm:
    @pytest.fixture
    def easy_client(self, monkeypatch):
        client = MelittaBleClient("AA:BB:CC:DD:EE:FF", auto_confirm_prompts=False)
        client._connected = True
        client._client = MagicMock(is_connected=True)
        client._auto_reconnect = False
        client._brew_lock = asyncio.Lock()
        client._protocol = MagicMock()
        client._start_verified_maintenance = AsyncMock(return_value=True)
        client.confirm_prompt = AsyncMock(return_value=True)
        monkeypatch.setattr(_ble_commands, "EASY_CLEAN_POLL_S", 0)
        return client

    async def _run(self, client):
        assert await client.start_easy_clean() is True
        await client._easy_clean_task

    async def test_two_prompts_get_two_oks(self, easy_client):
        _poll(easy_client, [_PROMPT, _PROMPT, _CLEANING])
        await self._run(easy_client)
        assert easy_client.confirm_prompt.await_count == 2
        for call in easy_client.confirm_prompt.await_args_list:
            assert call.kwargs == {"retries": 1}

    async def test_waits_for_entry(self, easy_client):
        _poll(easy_client, [_READY, _READY, _PROMPT, _CLEANING])
        await self._run(easy_client)
        assert easy_client.confirm_prompt.await_count == 1

    async def test_cleaning_ends_without_ok(self, easy_client):
        calls = _poll(easy_client, [_CLEANING])
        await self._run(easy_client)
        assert easy_client.confirm_prompt.await_count == 0
        assert len(calls) == 1

    async def test_other_prompt_is_not_confirmed(self, easy_client):
        _poll(easy_client, [_WATER, _WATER, _PROMPT, _CLEANING])
        await self._run(easy_client)
        assert easy_client.confirm_prompt.await_count == 1

    async def test_poll_none_is_skipped(self, easy_client):
        _poll(easy_client, [None, _PROMPT, _CLEANING])
        await self._run(easy_client)
        assert easy_client.confirm_prompt.await_count == 1

    async def test_leaving_easy_clean_ends(self, easy_client):
        calls = _poll(easy_client, [_PROMPT, _READY])
        await self._run(easy_client)
        assert easy_client.confirm_prompt.await_count == 1
        assert len(calls) == 2

    async def test_at_most_three_attempts(self, easy_client):
        calls = _poll(easy_client, [_PROMPT] * 5)
        await self._run(easy_client)
        assert easy_client.confirm_prompt.await_count == 3
        assert len(calls) == 3

    async def test_unacknowledged_ok_counts(self, easy_client, caplog):
        easy_client.confirm_prompt = AsyncMock(return_value=False)
        _poll(easy_client, [_PROMPT] * 5)
        with caplog.at_level(logging.WARNING, logger="melitta_barista"):
            await self._run(easy_client)
        assert easy_client.confirm_prompt.await_count == 3
        assert "not acknowledged" in caplog.text

    async def test_window_ends_loop(self, easy_client, monkeypatch):
        monkeypatch.setattr(_ble_commands, "EASY_CLEAN_CONFIRM_WINDOW_S", 0)
        calls = _poll(easy_client, [])
        await self._run(easy_client)
        assert calls == []
        assert easy_client.confirm_prompt.await_count == 0

    async def test_connection_change_ends_loop(self, easy_client):
        polls = []

        async def poll_status():
            polls.append(1)
            easy_client._client = MagicMock()
            return _PROMPT

        easy_client.poll_status = poll_status
        assert await easy_client.start_easy_clean() is True
        await easy_client._easy_clean_task
        assert easy_client.confirm_prompt.await_count == 0
        assert len(polls) == 1

    async def test_disconnect_ends_loop(self, easy_client):
        polls = []

        async def poll_status():
            polls.append(1)
            easy_client._connected = False
            return _PROMPT

        sent = []

        async def confirm_prompt(**kwargs):
            # Like the real one: nothing is written while disconnected.
            if easy_client.connected:
                sent.append(kwargs)
            return easy_client.connected

        easy_client.poll_status = poll_status
        easy_client.confirm_prompt = confirm_prompt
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
        assert await easy_client.start_easy_clean() is True
        assert easy_client._easy_clean_task is None
        assert easy_client.confirm_prompt.await_count == 0

    async def test_no_task_when_start_fails(self, easy_client):
        easy_client._start_verified_maintenance = AsyncMock(return_value=False)
        assert await easy_client.start_easy_clean() is False
        assert easy_client._easy_clean_task is None

    async def test_second_start_keeps_running_task(self, easy_client):
        gate = asyncio.Event()

        async def poll_status():
            await gate.wait()
            return _CLEANING

        easy_client.poll_status = poll_status
        assert await easy_client.start_easy_clean() is True
        first = easy_client._easy_clean_task
        assert first is not None
        assert await easy_client.start_easy_clean() is True
        assert easy_client._easy_clean_task is first
        gate.set()
        await first

    async def test_client_confirm_prompt_passes_retries(self, easy_client):
        # Real confirm_prompt, not the fixture mock.
        easy_client.confirm_prompt = MelittaBleClient.confirm_prompt.__get__(easy_client)
        easy_client._on_status(_PROMPT)
        easy_client._protocol.confirm_prompt = AsyncMock(return_value=True)
        assert await easy_client.confirm_prompt(retries=1) is True
        assert easy_client._protocol.confirm_prompt.await_args.kwargs["retries"] == 1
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
