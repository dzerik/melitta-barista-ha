"""Catalog validation, offline replay, local profiles and inline BLE diagnostics."""

import asyncio
import json
import struct
from unittest.mock import MagicMock

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import Unauthorized
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.melitta_barista import panel_api
from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.brands import get_profile
from custom_components.melitta_barista.brands.nivona._catalog import (
    PROFILES, ProfileError, parse_draft,
)
from custom_components.melitta_barista.brands.nivona._replay import samples
from custom_components.melitta_barista.const import DOMAIN
from custom_components.melitta_barista.sensor import MelittaStateSensor
from custom_components.melitta_barista.status_editor import StatusEditor, display_status


def machine(hass, address="11:22:33:44:55:66"):
    entry = MockConfigEntry(domain=DOMAIN, state=ConfigEntryState.LOADED, data={"brand": "nivona"})
    entry.add_to_hass(hass)
    client = MelittaBleClient(address, brand=get_profile("nivona"))
    client._connected = True
    client._client = MagicMock(is_connected=True)
    client._dis_info = {"model": "NIVO 8112"}
    client._serial = "81121040000000000"
    client._firmware = "1040G017B17"
    client._protocol.set_family(None, status_profile_key="ef1040")
    client._protocol.set_status_callback(client._on_status)
    client.status_editor = StatusEditor(hass, entry, client)
    entry.runtime_data = client
    return entry, client


def wire(client, process=4, phase=1, message=0, progress=50):
    return client._protocol.build_frame("HX", struct.pack(">hhhh", process, phase, message, progress))


async def draft(client):
    snapshot = await client.status_editor.handle({"action": "read"})
    assert snapshot["profile"] == "ef1040"
    assert snapshot["model"] == "8112"
    assert snapshot["firmware"] == client.firmware_version
    return {
        **{key: snapshot[key] for key in ("profile", "model", "revision")},
        "yaml": snapshot["stock"].replace("4: PRODUCT", "4: READY") + "# private note\n",
    }


@pytest.mark.parametrize("name", PROFILES)
def test_all_builtin_profiles_roundtrip(name):
    profile = PROFILES[name]
    assert parse_draft(profile.to_yaml(), name) == profile


@pytest.mark.parametrize(("change", "line"), [
    ("  3: READY\n  3: PRODUCT", 5),
    ("  3: invalid", 4),
    ("  3: !!python/object:test {}", 4),
    ("  3: [READY]", 4),
    ("  3: &a READY\n  6: *a", 4),
    ("  03: READY", 4),
    ("  32768: READY", 4),
    ("  -32769: READY", 4),
])
def test_reject_unsafe_and_invalid_mappings(change, line):
    source = PROFILES["ef1040"].to_yaml().replace("  3: READY", change)
    with pytest.raises(ProfileError) as err:
        parse_draft(source, "ef1040")
    assert err.value.line == line


def test_reject_message_zero_wrong_binding_and_oversize():
    source = PROFILES["ef1040"].to_yaml()
    with pytest.raises(ProfileError):
        parse_draft(source, "ef698")
    with pytest.raises(ProfileError):
        parse_draft(source + "  0: wait\n", "ef1040")
    with pytest.raises(ProfileError, match="commands"):
        parse_draft(source + "commands: {}\n", "ef1040")
    with pytest.raises(ProfileError):
        parse_draft(source + "#" * 16384, "ef1040")


async def test_per_entry_profile_retains_control_state_and_redecodes_history(hass):
    entry, client = machine(hass)
    _, other = machine(hass, "22:33:44:55:66:77")
    for device in (client, other):
        device._on_notification(1, wire(device))
    editor = client.status_editor
    args = await draft(client)
    native = client.status
    assert native.is_brewing
    assert client.capabilities is None
    notify = MagicMock()
    editor.listeners.add(notify)
    assert (await editor.handle({**args, "action": "apply"}))["active"]
    notify.assert_called_once()
    assert display_status(client).process.name == "READY"
    assert display_status(client).brew_blocked
    assert display_status(other).is_brewing
    assert client.status is native and native.is_brewing
    payload = panel_api._build_status_payload(client)["status"]
    assert payload["process"] == "READY" and payload["is_brewing"]
    attrs = MelittaStateSensor(client, entry, "Nivona").extra_state_attributes
    assert attrs["process_token"] == "READY" and attrs["is_brewing"]
    row = panel_api._recent_frames(client)[0]["decoded"][0]
    assert row["local"] and row["process"] == "READY"
    with pytest.raises(ValueError, match="profile_changed"):
        await editor.handle({**args, "action": "reset"})
    client.status_editor = restored = StatusEditor(hass, entry, client)
    await restored.load()
    assert display_status(client).process.name == "READY"
    client._dis_info["model"] = "NIVO 8101"
    assert display_status(client) is native
    client._dis_info["model"] = "NIVO 8112"
    args = await draft(client)
    assert not (await restored.handle({**args, "action": "reset"}))["saved"]
    assert await StatusEditor(hass, entry, client).store.async_load() is None
    assert display_status(client) is native
    assert panel_api._recent_frames(client)[0]["decoded"][0]["phase"] == "GRINDING"


async def test_conflicting_tabs_and_inactive_after_stock_change(hass):
    entry, client = machine(hass)
    client._on_notification(1, wire(client))
    editor = client.status_editor
    args = await draft(client)
    results = await asyncio.gather(
        *(editor.handle({**args, "action": "apply"}) for _ in range(2)), return_exceptions=True,
    )
    assert sum(isinstance(result, ValueError) for result in results) == 1
    await editor.store.async_save({**editor.saved, "base": "old"})
    client.status_editor = restored = StatusEditor(hass, entry, client)
    await restored.load()
    assert display_status(client) is client.status
    snapshot = await restored.handle({"action": "read"})
    assert snapshot["saved"] and not snapshot["active"]


async def test_offline_model_and_damaged_store_use_stock_profile(hass):
    _, client = machine(hass)
    editor = client.status_editor
    await editor.store.async_save({"profile": "ef1040", "yaml": 7})
    await editor.load()
    snapshot = await editor.handle({"action": "read"})
    assert snapshot["profile"] == "ef1040" and not snapshot["active"]
    assert snapshot["yaml"] == PROFILES["ef1040"].to_yaml()
    assert client.status is None and client.capabilities is None


async def test_private_replies_stay_out_of_previews(hass):
    _, client = machine(hass)
    client._on_notification(1, client._protocol.build_frame("HL", b"secret".ljust(20)))
    assert len(client._recent_frames) == 1
    assert set(panel_api._recent_frames(client)[0]) == {"ts", "len", "hex"}
    assert "_replies" not in client._recent_frames[0]


async def test_replay_excludes_identity_and_does_not_mutate_live_state(hass):
    _, client = machine(hass)
    for process in [3, 4, 4, 3]:
        client._on_notification(1, wire(client, process))
    args = await draft(client)
    action = {**args, "action": "compare"}
    report = (await client.status_editor.handle(action))["report"]
    assert report["frames"][0]["ts"] == 0
    assert len(report["frames"]) == 4 and len(report["timeline"]) == 3
    assert "4: PRODUCT" in report["diff"]
    assert report["before"]["brew_started"] == 1
    assert "brew_started" not in report["after"]
    assert all(secret not in json.dumps(report) for secret in (client.address, client.serial_number, "private note"))
    assert not client.status_editor.saved
    assert (await client.status_editor.handle({**action, "frames": report["frames"]}))["report"] == report


def test_reject_malformed_or_out_of_order_recording():
    row = {"cmd": "HX", "ts": 10, "hex": "00" * 8}
    for rows in ([row] * 201, [row, {**row, "ts": 8}], [{**row, "cmd": "HU"}],
                 [{**row, "hex": "xx" * 8}], [{**row, "ts": float("nan")}]):
        with pytest.raises(ValueError):
            samples(rows)


async def test_admin_only_validation_returns_line_and_column(hass):
    entry, client = machine(hass)
    client._on_notification(1, wire(client))
    args = await draft(client)
    panel_api.async_register_panel_websocket(hass)
    kind = f"{DOMAIN}/status_profile"
    handler, schema = hass.data["websocket_api"][kind]
    message = schema({**args, "action": "validate", "id": 1, "type": kind, "entry_id": entry.entry_id,
                      "yaml": args["yaml"].replace("3: READY", "3: INVALID")})
    connection = MagicMock()
    connection.user.is_admin = False
    with pytest.raises(Unauthorized):
        handler(hass, connection, message)
    connection.user.is_admin = True
    result = asyncio.get_running_loop().create_future()
    connection.send_result.side_effect = lambda _id, payload: result.set_result(payload)
    connection.async_handle_exception.side_effect = lambda _msg, error: result.set_exception(error)
    handler(hass, connection, message)
    reply = await asyncio.wait_for(result, 2)
    assert not reply["valid"] and reply["line"] == 4 and reply["column"] > 0


async def test_melitta_editor_demo_uses_only_recorded_nivona_frames(hass):
    entry = MockConfigEntry(domain=DOMAIN, state=ConfigEntryState.LOADED, data={"brand": "melitta"})
    entry.add_to_hass(hass)
    client = entry.runtime_data = MelittaBleClient("11:22:33:44:55:66")
    client._protocol._frame_log.append({"cmd": "HX", "hex": "ff" * 8, "ts": 10, "len": 8})
    panel_api.async_register_panel_websocket(hass)
    kind = f"{DOMAIN}/status_profile"
    handler, schema = hass.data["websocket_api"][kind]
    ws = MagicMock()

    async def request(action, **args):
        response = asyncio.get_running_loop().create_future()
        ws.send_result.side_effect = lambda _id, data: response.set_result(data)
        ws.send_error.side_effect = lambda _id, code, message: response.set_result((code, message))
        ws.async_handle_exception.side_effect = lambda _msg, error: response.set_exception(error)
        handler(hass, ws, schema({
            "type": kind, "action": action, "id": 1, "entry_id": entry.entry_id, "demo": True, **args,
        }))
        return await asyncio.wait_for(response, 2)

    ws.user.is_admin = False
    with pytest.raises(Unauthorized):
        await request("read")
    ws.user.is_admin = True
    snapshot = await request("read")
    assert snapshot["demo"] and snapshot["model"] == "8112"
    assert snapshot["report"]["before"] == snapshot["report"]["after"]
    assert len(snapshot["report"]["frames"]) == 200 and len(snapshot["report"]["timeline"]) == 10
    assert snapshot["report"]["before"]["brew_finished"] == 1
    args = {k: snapshot[k] for k in ("model", "profile", "revision")}
    source = snapshot["yaml"].replace("1: GRINDING", "1: PREPARE")
    assert (await request("validate", yaml=source, **args))["valid"]
    assert not (await request("validate", yaml=source + "bad: value", **args))["valid"]
    report = (await request("compare", yaml=source, **args))["report"]
    assert report["demo"] and "PREPARE" in report["diff"]
    assert report["timeline"][6]["before"]["phase"] == "GRINDING"
    assert report["timeline"][6]["after"]["phase"] == "PREPARE"
    assert (await request("read"))["yaml"] == snapshot["stock"]
    for action in ("apply", "reset"):
        assert await request(action, yaml=source, **args) == ("invalid_input", "demo_read_only")
        assert (await request(action, demo=False, yaml=source, **args))[0] == "profile_unavailable"
    assert client.status is None and len(client._protocol._frame_log) == 1
    assert await StatusEditor(hass, entry, client).store.async_load() is None


async def test_split_multiple_and_invalid_frames_are_correlated(hass):
    entry, client = machine(hass)
    frame = wire(client, 4, 2, 4)
    bad = bytearray(frame)
    bad[-2] ^= 1
    client._on_notification(1, bad)
    client._on_notification(1, frame[:5])
    client._on_notification(1, frame[5:] + wire(client, 3, 0) + b"SA\xbeESN\xb1E")
    connection = MagicMock()
    panel_api._ws_diagnostics(hass, connection, {"entry_id": entry.entry_id, "id": 1})
    rows = connection.send_result.call_args.args[1]["recent_frames"]
    assert len(rows) == 3
    assert not any("decoded" in row or "_replies" in row for row in rows[:2])
    assert "_replies" not in rows[2]
    decoded = rows[2]["decoded"]
    assert [r["cmd"] for r in decoded] == ["HX", "HX", "A", "N"]
    assert decoded[0]["action"] == "FILL_WATER" and decoded[0]["phase"] == "COFFEE"
    assert decoded[0]["codes"] == [4, 2, 4, 50]
    assert decoded[1]["process"] == "READY"
    assert rows[2]["hex"] == (frame[5:] + wire(client, 3, 0) + b"SA\xbeESN\xb1E").hex()


async def test_register_allowlist_and_melitta_layout(hass):
    _, client = machine(hass)
    client._capabilities = client.brand.capabilities_for("79x")
    for address in [215, 32767]:
        client._on_notification(1, client._protocol.build_frame("HR", struct.pack(">hi", address, 196610)))
    rows = panel_api._recent_frames(client)
    hr = rows[0]["decoded"][0]
    assert (hr["register"], hr["value"], hr["meaning"], hr["unit"]) == (215, 196610, 2, "count")
    assert "decoded" not in rows[1]
    other = MelittaBleClient("11:22:33:44:55:77")
    other._on_notification(1, wire(other, 4, 2, 0x401))
    hx = panel_api._recent_frames(other)[0]["decoded"][0]
    assert hx["codes"] == [4, 2, 4, 1, 50]
    assert hx["info"] == ["EASY_CLEAN"] and hx["process"] == "PRODUCT"
