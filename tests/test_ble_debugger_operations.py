"""Exercise debugger operations through the normal client, mocking only BLE I/O."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from custom_components.melitta_barista import debug_operations as ops
from custom_components.melitta_barista import protocol as protocol_module
from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.brands import get_profile
from custom_components.melitta_barista.coffee_platform.domain import (
    MachineProcess,
    MachineStatus,
)


def client_for(model="778"):
    melitta = model.startswith("8") and len(model) == 4
    brand = get_profile("melitta" if melitta else "nivona")
    client = MelittaBleClient("AA:BB:CC:DD:EE:FF", device_name=model, brand=brand)
    client._capabilities = (
        brand.capabilities_for("barista_t" if model == "8301" else "barista_ts")
        if melitta
        else brand.capabilities_for_model(f"{model}000000000000")
    )
    client._client = SimpleNamespace(is_connected=True, write_gatt_char=AsyncMock())
    client._connected = True
    client._protocol._frame_timeout = 0.02
    caps = client.capabilities
    client._protocol.set_family(
        caps.family_key, status_profile_key=caps.status_profile_key
    )
    client._protocol.set_status_callback(client._on_status)
    ready_code = 2 if melitta else (3 if caps.family_key in ("8000", "9101") else 8)
    client._protocol._dispatch_frame("HX", ready_code.to_bytes(2, "big") + bytes(6))
    return client


def session(client):
    return ops.DebugOperations(client, "entry1", lambda: True)


def fields(debugger):
    return {row["field"]: row for row in debugger.catalog()["fields"]}


def test_catalog_uses_verified_model_descriptors():
    client = client_for()
    caps = client.capabilities
    client._capabilities = replace(
        caps,
        settings=tuple(
            replace(s, is_writable=False) if s.setting_id == 101 else s
            for s in caps.settings
        ),
    )
    catalog = fields(session(client))
    assert catalog["statistic:642"]["operations"] == ["read_statistic"]
    assert catalog["setting:101"]["operations"] == ["read_setting"]
    assert "statistic:642" not in fields(session(client_for("795")))
    assert "setting:16" not in fields(session(client_for("8301")))
    assert (
        "write_setting"
        in fields(session(client_for("8601")))["setting:16"]["operations"]
    )
    with pytest.raises(ValueError):
        session(client).preview("user", "write_setting", "setting:101", 1)
    client._client.write_gatt_char.assert_not_called()


@pytest.mark.parametrize(
    ("operation", "field", "value"),
    [
        ("write_setting", "statistic:642", 1),
        ("read_setting", "statistic:642", None),
        ("read_setting", "setting:650", None),
        ("write_setting", "setting:13", 5),
        ("write_setting", "setting:13", True),
        ("send", "setting:11", 1),
        ("read_setting", "setting:11", 1),
        ("write_setting", "setting:11", 5),
    ],
)
def test_unknown_or_invalid_operation_has_no_transport_effect(operation, field, value):
    client = client_for("8301")
    with pytest.raises(ValueError):
        session(client).preview("user", operation, field, value)
    client._client.write_gatt_char.assert_not_called()


def test_previews_encode_only_application_data_and_do_not_poll():
    client = client_for("8301")
    debug = session(client)
    preview = debug.preview("user", "write_setting", "setting:11", 2)
    assert preview["encoded_hex"] == "000b00000002"
    assert preview["command"] == "HW"
    assert preview["old_value"] is None
    assert debug.preview("user", "read_setting", "setting:11")["encoded_hex"] == "000b"
    client._client.write_gatt_char.assert_not_called()


async def test_read_preserves_packed_and_zero_values_and_updates_known_setting():
    client = client_for("795")
    debug = session(client)
    replies = iter(["00d600010002", "006500000000"])
    client._client.write_gatt_char.side_effect = lambda *a, **k: (
        client._protocol._dispatch_frame("HR", bytes.fromhex(next(replies)))
    )
    read = await debug.read("statistic:214")
    assert (read["raw"], read["value"]) == (65538, 2)
    read = await debug.execute("user", "read_setting", "setting:101")
    assert read["status"] == "read" and read["raw"] == 0
    assert debug.preview("user", "write_setting", "setting:101", 1)["old_value"] == 0


@pytest.mark.parametrize(
    "invalidate", ["busy", "disconnected", "reconnected", "model", "disabled"]
)
async def test_confirmation_rechecks_device_and_availability(invalidate):
    client = client_for("8301")
    debug = session(client)
    token = debug.preview("user", "write_setting", "setting:11", 2)["confirmation"]
    transport = client._client.write_gatt_char
    if invalidate == "busy":
        client._on_status(MachineStatus(process=MachineProcess.CLEANING))
    elif invalidate == "disconnected":
        client._connected = False
    elif invalidate == "reconnected":
        client._client = SimpleNamespace(is_connected=True, write_gatt_char=transport)
    elif invalidate == "model":
        client._capabilities = client.brand.capabilities_for("barista_ts")
    else:
        debug.close()
    with pytest.raises(ValueError):
        await debug.execute("user", "write_setting", "setting:11", 2, token)
    transport.assert_not_called()


async def test_lifecycle_rechecked_after_waiting_for_transport_lock():
    client = client_for("8301")
    debug = session(client)
    token = debug.preview("user", "write_setting", "setting:11", 2)["confirmation"]
    async with client._write_lock:
        task = asyncio.create_task(
            debug.execute("user", "write_setting", "setting:11", 2, token)
        )
        await asyncio.sleep(0)
        debug.close()
    with pytest.raises(ValueError):
        await task
    client._client.write_gatt_char.assert_not_called()


async def test_token_is_bound_to_user_value_and_expiry(monkeypatch):
    client = client_for("8301")
    debug = session(client)
    token = debug.preview("admin1", "write_setting", "setting:11", 2)["confirmation"]
    for user, value in [("admin2", 2), ("admin1", 1)]:
        with pytest.raises(ValueError):
            await debug.execute(user, "write_setting", "setting:11", value, token)
    monkeypatch.setattr(ops, "monotonic", lambda: float("inf"))
    with pytest.raises(ValueError):
        await debug.execute("admin1", "write_setting", "setting:11", 2, token)
    client._client.write_gatt_char.assert_not_called()


async def test_write_timeout_is_single_attempt_and_confirmation_is_consumed():
    client = client_for("8301")
    debug = session(client)
    token = debug.preview("user", "write_setting", "setting:11", 2)["confirmation"]
    result = await debug.execute("user", "write_setting", "setting:11", 2, token)
    assert result["status"] == "unknown_outcome"
    with pytest.raises(ValueError):
        await debug.execute("user", "write_setting", "setting:11", 2, token)
    assert client._client.write_gatt_char.await_count == 1
    assert (await debug.read("setting:11"))["status"] == "no_response"


@pytest.mark.parametrize(
    ("ack", "reply", "expected"),
    [
        ("A", 2, "verified"),
        ("A", 1, "acknowledged"),
        ("A", None, "acknowledged"),
        ("N", None, "rejected"),
    ],
)
async def test_write_acknowledgement_is_distinct_from_verified_readback(
    ack, reply, expected
):
    client = client_for("8301")
    debug = session(client)

    async def respond(_, data, **kwargs):
        if data[1:3] == b"HW":
            client._protocol._dispatch_frame(ack, b"")
        elif reply is not None:
            client._protocol._dispatch_frame(
                "HR", b"\x00\x0b" + reply.to_bytes(4, "big")
            )

    client._client.write_gatt_char.side_effect = respond
    token = debug.preview("user", "write_setting", "setting:11", 2)["confirmation"]
    result = await debug.execute("user", "write_setting", "setting:11", 2, token)
    assert result["status"] == expected
    assert result.get("read_back") == reply
    assert client._client.write_gatt_char.await_count == (2 if ack == "A" else 1)


def test_ts_only_setting_requires_consistent_model_evidence():
    client = client_for("8301")
    client._capabilities = client.brand.capabilities_for("barista_ts")
    assert "setting:16" not in fields(session(client))


async def test_queue_does_not_send_after_confirmation_expires(monkeypatch):
    client = client_for("8301")
    debug = session(client)
    token = debug.preview("user", "write_setting", "setting:11", 2)["confirmation"]
    async with client._write_lock:
        task = asyncio.create_task(
            debug.execute("user", "write_setting", "setting:11", 2, token)
        )
        await asyncio.sleep(0)
        monkeypatch.setattr(ops, "monotonic", lambda: float("inf"))
    with pytest.raises(ValueError, match="invalid_confirmation"):
        await task
    client._client.write_gatt_char.assert_not_called()


async def test_pending_confirmations_are_bounded():
    client = client_for("8301")
    debug = session(client)
    oldest = debug.preview("user", "write_setting", "setting:11", 2)["confirmation"]
    for _ in range(32):
        debug.preview("user", "write_setting", "setting:11", 2)
    with pytest.raises(ValueError, match="invalid_confirmation"):
        await debug.execute("user", "write_setting", "setting:11", 2, oldest)
    client._client.write_gatt_char.assert_not_called()


async def test_duplicate_previews_cannot_issue_two_writes():
    client = client_for("8301")
    debug = session(client)
    first = debug.preview("user1", "write_setting", "setting:11", 2)["confirmation"]
    second = debug.preview("user2", "write_setting", "setting:11", 2)["confirmation"]
    results = await asyncio.gather(
        debug.execute("user1", "write_setting", "setting:11", 2, first),
        debug.execute("user2", "write_setting", "setting:11", 2, second),
        return_exceptions=True,
    )
    assert results[0]["status"] == "unknown_outcome"
    assert isinstance(results[1], ValueError)
    with pytest.raises(ValueError):
        await debug.execute("user2", "write_setting", "setting:11", 2, second)
    assert client._client.write_gatt_char.await_count == 1


@pytest.mark.parametrize(
    "action",
    [
        "maintenance",
        "melitta_brew",
        "nivona_brew",
        "confirm",
        "cancel",
        "admin_command",
    ],
)
async def test_cached_ready_invalid_until_status_after_machine_action(action):
    client = client_for("778" if action == "nivona_brew" else "8301")
    debug = session(client)
    protocol = client._protocol
    protocol.set_status_callback(client._on_status)
    setting = "setting:101" if action == "nivona_brew" else "setting:11"
    ready = bytes.fromhex("0002000000000000")
    if action == "nivona_brew":
        protocol.set_family(
            client.capabilities.family_key,
            status_profile_key=client.capabilities.status_profile_key,
        )
        ready = bytes.fromhex("0008000000000000")

    async def acknowledge(_, data, **kwargs):
        if data[-1:] != b"E":
            return
        protocol._dispatch_frame("HX", ready)  # Delayed poll reply before the ACK.
        protocol._dispatch_frame("A", b"")

    client._client.write_gatt_char.side_effect = acknowledge
    start = {
        "maintenance": client.start_easy_clean,
        "melitta_brew": lambda: protocol.start_process(
            client._write_ble, MachineProcess.PRODUCT
        ),
        "nivona_brew": lambda: protocol.start_process_nivona(client._write_ble, 0),
        "confirm": lambda: protocol.confirm_prompt(client._write_ble),
        "cancel": lambda: protocol.cancel_process(
            client._write_ble, MachineProcess.PRODUCT
        ),
        "admin_command": lambda: protocol.execute_command(client._write_ble, 42),
    }[action]
    assert await start()
    count = client._client.write_gatt_char.await_count
    with pytest.raises(ValueError, match="busy"):
        await debug.read(setting)
    assert client._client.write_gatt_char.await_count == count
    protocol._dispatch_frame("HX", ready)
    assert debug.preview("user", "read_setting", setting)["command"] == "HR"


async def test_queued_debugger_write_checks_completed_action_at_send_time():
    client = client_for("8301")
    protocol = client._protocol
    debug = session(client)
    token = debug.preview("user", "write_setting", "setting:11", 2)["confirmation"]
    commands = []

    async def acknowledge(_, data, **kwargs):
        if data[:1] == b"S":
            commands.append(bytes(data[1:3]))
        if data[-1:] == b"E":
            protocol._dispatch_frame("A", b"")

    client._client.write_gatt_char.side_effect = acknowledge
    async with protocol._lock:
        # Both pass admission before the action takes the shared protocol lock.
        start = asyncio.create_task(client.start_easy_clean())
        write = asyncio.create_task(
            debug.execute("user", "write_setting", "setting:11", 2, token)
        )
        await asyncio.sleep(0)
    assert await start
    with pytest.raises(ValueError, match="busy"):
        await write
    assert commands == [b"HE"]


async def test_action_queued_for_ble_write_excludes_manual_request():
    client = client_for("8301")
    protocol = client._protocol
    debug = session(client)
    token = debug.preview("user", "write_setting", "setting:11", 2)["confirmation"]

    async def ack(_, data, **kwargs):
        if data[-1:] == b"E":
            protocol._dispatch_frame("A", b"")

    client._client.write_gatt_char.side_effect = ack
    async with client._write_lock:
        start = asyncio.create_task(client.start_easy_clean())
        await asyncio.sleep(0)
        with pytest.raises(ValueError, match="busy"):
            await debug.execute("user", "write_setting", "setting:11", 2, token)
        client._client.write_gatt_char.assert_not_called()
    assert await start


async def test_timeout_needs_new_status_but_preparing_setting_write_does_not():
    client = client_for("9101")
    protocol = client._protocol
    debug = session(client)
    assert not await protocol.start_process_nivona(client._write_ble, 0)
    with pytest.raises(ValueError, match="busy"):
        await debug.read("setting:119")
    protocol.set_family("9101", status_profile_key="ef1109")
    protocol.set_status_callback(client._on_status)
    protocol._dispatch_frame("HX", bytes.fromhex("0003000000000000"))
    commands = []

    async def respond(_, data, **kwargs):
        if data[:1] == b"S":
            commands.append(bytes(data[1:3]))
        if data[-1:] != b"E":
            return
        command = commands[-1]
        if command == b"HX":
            protocol._dispatch_frame("HX", bytes.fromhex("0003000000000000"))
        elif command == b"HR":
            protocol._dispatch_frame("HR", bytes.fromhex("007700000003"))
        else:
            protocol._dispatch_frame("A", b"")

    client._client.write_gatt_char.side_effect = respond
    token = debug.preview("user", "write_setting", "setting:119", 3)["confirmation"]
    result = await debug.execute("user", "write_setting", "setting:119", 3, token)
    assert result == {"status": "verified", "read_back": 3}
    assert commands == [b"HX", b"HE", b"HW", b"HR"]


@pytest.mark.parametrize("wait_for_lock", [False, True])
async def test_connected_link_requires_recent_full_hx_before_write(
    monkeypatch, wait_for_lock
):
    now = 100.0
    monkeypatch.setattr(
        protocol_module,
        "time",
        SimpleNamespace(time=lambda: now, monotonic=lambda: now),
    )
    client = client_for("8301")
    client._poll_interval = 60.0
    client._frame_timeout = 4
    debug = session(client)
    now = 160.5  # Regular poll may still be awaiting its response.
    token = debug.preview("user", "write_setting", "setting:11", 2)["confirmation"]
    if wait_for_lock:
        async with client._write_lock:
            task = asyncio.create_task(
                debug.execute("user", "write_setting", "setting:11", 2, token)
            )
            await asyncio.sleep(0)
            now = 164.1
        with pytest.raises(ValueError, match="busy"):
            await task
    else:
        now = 164.1
        with pytest.raises(ValueError, match="busy"):
            await debug.execute("user", "write_setting", "setting:11", 2, token)
    client._client.write_gatt_char.assert_not_called()
    client._protocol._dispatch_frame("HX", b"\x00\x02")
    with pytest.raises(ValueError, match="busy"):
        await debug.read("setting:11")
    client._protocol._dispatch_frame("HX", bytes.fromhex("0002000000000000"))
    assert debug.preview("user", "read_setting", "setting:11")["command"] == "HR"
