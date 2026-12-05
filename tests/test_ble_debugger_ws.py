"""Access and lifecycle tests for the entry-scoped BLE debugger."""

import asyncio
from unittest.mock import MagicMock, patch

import pytest
import voluptuous as vol
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import Unauthorized
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.melitta_barista import (
    _async_update_listener,
    _runtime_configuration,
    panel_api,
)
from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.const import DOMAIN


def machine(hass, options):
    entry = MockConfigEntry(
        domain=DOMAIN,
        options=options,
        state=ConfigEntryState.LOADED,
    )
    entry.add_to_hass(hass)
    client = MelittaBleClient("11:22:33:44:55:66")
    client._client = MagicMock()
    client.set_debug_trace = MagicMock(wraps=client.set_debug_trace)
    entry.runtime_data = client
    return entry


def browser(name="admin", admin=True):
    ws = MagicMock()
    ws.user.id = name
    ws.user.is_admin = admin
    ws.subscriptions = {}
    ws.next_id = 1
    return ws


async def request(hass, ws, command, entry, **args):
    message_id = ws.next_id
    ws.next_id += 1
    reply = asyncio.get_running_loop().create_future()
    ws.send_result.side_effect = lambda _id, payload: reply.set_result(payload)
    ws.send_error.side_effect = lambda _id, code, _msg: reply.set_result(
        {"error": code}
    )
    ws.async_handle_exception.side_effect = lambda _msg, error: reply.set_exception(
        error
    )
    kind = f"{DOMAIN}/debug/{command}"
    msg = {"id": message_id, "type": kind, "entry_id": entry.entry_id, **args}
    handler, schema = hass.data["websocket_api"][kind]
    handler(hass, ws, schema(msg))
    return await asyncio.wait_for(reply, 2)


async def test_registered_debug_commands_require_admin_and_explicit_entry(hass):
    panel_api.async_register_panel_websocket(hass)
    ws = browser(admin=False)
    entry = machine(hass, {"ble_debugger": True})
    for name in (
        "open",
        "close",
        "trace",
        "decode",
        "import",
        "export",
        "snapshot",
        "catalog",
        "preview",
        "execute",
    ):
        key = f"{DOMAIN}/debug/{name}"
        assert key in hass.data["websocket_api"]
        handler, schema = hass.data["websocket_api"][key]
        with pytest.raises(vol.Invalid):
            schema({"id": 1, "type": key})
        with pytest.raises(Unauthorized):
            handler(hass, ws, {"id": 1, "type": key, "entry_id": entry.entry_id})
    entry.runtime_data.set_debug_trace.assert_not_called()


async def test_debugger_missing_option_and_cross_entry_session(hass):
    disabled, enabled = machine(hass, {}), machine(hass, {"ble_debugger": True})
    panel_api.async_register_panel_websocket(hass)
    ws = browser()
    assert (await request(hass, ws, "open", disabled))["error"] == "debugger_disabled"
    token = (await request(hass, ws, "open", enabled))["session_id"]
    assert (await request(hass, ws, "trace", disabled, session_id=token))[
        "error"
    ] == "debugger_disabled"
    second = machine(hass, {"ble_debugger": True})
    assert (await request(hass, ws, "trace", second, session_id=token))[
        "error"
    ] == "invalid_session"
    assert (await request(hass, browser("other"), "trace", enabled, session_id=token))[
        "error"
    ] == "invalid_session"
    disabled.runtime_data.set_debug_trace.assert_not_called()
    second.runtime_data.set_debug_trace.assert_not_called()
    disabled.runtime_data._client.write_gatt_char.assert_not_called()
    enabled.runtime_data._client.write_gatt_char.assert_not_called()


async def test_catalog_includes_selected_and_available_offline_decoder_models(hass):
    from .test_ble_debugger_operations import client_for

    entry = machine(hass, {"ble_debugger": True})
    entry.runtime_data = client_for("778")
    panel_api.async_register_panel_websocket(hass)
    ws = browser()
    token = (await request(hass, ws, "open", entry))["session_id"]
    catalog = await request(hass, ws, "catalog", entry, session_id=token)
    assert (catalog["profile"], catalog["variant"]) == ("nivona", "778")
    assert {"778", "795", "700"} <= set(catalog["decoder_variants"]["nivona"])
    assert "barista_ts" in catalog["decoder_variants"]["melitta"]
    entry.runtime_data._client.write_gatt_char.assert_not_called()


async def test_admins_share_capture_until_last_disconnect(hass):
    entry = machine(hass, {"ble_debugger": True})
    panel_api.async_register_panel_websocket(hass)
    first, second = browser(), browser("other")
    await request(hass, first, "open", entry)
    token = (await request(hass, second, "open", entry))["session_id"]
    assert entry.runtime_data.set_debug_trace.call_count == 1
    for unsubscribe in first.subscriptions.values():
        unsubscribe()
    assert (await request(hass, second, "trace", entry, session_id=token))["rows"] == []
    await request(hass, second, "close", entry, session_id=token)
    entry.runtime_data.set_debug_trace.assert_called_with(None)
    assert not second.subscriptions


async def test_debugger_disablement_invalidates_token_and_capture(hass):
    entry = machine(hass, {"ble_debugger": True})
    panel_api.async_register_panel_websocket(hass)
    ws = browser()
    token = (await request(hass, ws, "open", entry))["session_id"]
    configured = _runtime_configuration(entry)
    hass.config_entries.async_update_entry(entry, options={"ble_debugger": False})
    with patch.object(hass.config_entries, "async_reload"):
        await _async_update_listener(hass, entry, configured=configured)
    entry.runtime_data.set_debug_trace.assert_called_with(None)
    assert not ws.subscriptions
    hass.config_entries.async_update_entry(entry, options={"ble_debugger": True})
    assert (await request(hass, ws, "trace", entry, session_id=token))[
        "error"
    ] == "invalid_session"


async def test_debugger_option_only_reuses_live_connection(hass):
    """Opening the debugger through OptionsFlow does not restart the BLE client."""
    from .test_init import _setup_entry_with_client
    from . import MOCK_CONFIG_DATA

    mock_entry = MockConfigEntry(
        domain=DOMAIN, data=MOCK_CONFIG_DATA, unique_id="aabbccddeeff"
    )
    await _setup_entry_with_client(hass, mock_entry)
    menu = await hass.config_entries.options.async_init(mock_entry.entry_id)
    form = await hass.config_entries.options.async_configure(
        menu["flow_id"],
        user_input={"next_step_id": "advanced"},
    )
    with patch.object(hass.config_entries, "async_reload") as reload_entry:
        await hass.config_entries.options.async_configure(
            form["flow_id"],
            user_input={"ble_debugger": True},
        )
        await hass.async_block_till_done()
        reload_entry.assert_not_awaited()
        hass.config_entries.async_update_entry(
            mock_entry,
            options={**mock_entry.options, "ble_connect_timeout": 56},
        )
        await hass.async_block_till_done()
        reload_entry.assert_awaited_once_with(mock_entry.entry_id)


async def test_diagnostics_reports_availability_without_starting_debugger(hass):
    for options, want in (({}, False), ({"ble_debugger": True}, True)):
        entry = machine(hass, options)
        ws = browser()
        panel_api._ws_diagnostics(hass, ws, {"id": 7, "entry_id": entry.entry_id})
        result = ws.send_result.call_args.args[1]
        assert result["debugger_available"] is want
        assert result["debugger_model"] == entry.runtime_data.model_name
        assert "recent_frames" in result
        entry.runtime_data.set_debug_trace.assert_not_called()


async def test_unload_closes_debugger_and_fresh_entry_rejects_old_token(hass):
    from custom_components.melitta_barista import async_unload_entry

    entry = machine(hass, {"ble_debugger": True})
    panel_api.async_register_panel_websocket(hass)
    ws = browser()
    token = (await request(hass, ws, "open", entry))["session_id"]
    with (
        patch.object(hass.config_entries, "async_unload_platforms", return_value=True),
        patch.object(entry.runtime_data, "disconnect"),
        patch("custom_components.melitta_barista._async_unregister_panel"),
    ):
        assert await async_unload_entry(hass, entry)
    assert not ws.subscriptions
    entry.runtime_data.set_debug_trace.assert_called_with(None)
    assert (await request(hass, ws, "trace", entry, session_id=token))[
        "error"
    ] == "invalid_session"


async def test_new_browser_after_reconnect_starts_a_fresh_ring(hass):
    entry = machine(hass, {"ble_debugger": True})
    panel_api.async_register_panel_websocket(hass)
    first, second = browser(), browser("other")
    await request(hass, first, "open", entry)
    old_ring = entry.runtime_data.set_debug_trace.call_args.args[0]
    entry.runtime_data._client = MagicMock()
    await request(hass, second, "open", entry)
    assert not first.subscriptions
    assert entry.runtime_data.set_debug_trace.call_args.args[0] is not old_ring


async def test_concurrent_admin_confirmations_send_one_write(hass):
    from .test_ble_debugger_operations import client_for

    entry = machine(hass, {"ble_debugger": True})
    client = entry.runtime_data = client_for("8301")
    panel_api.async_register_panel_websocket(hass)
    first, second = browser(), browser("other")
    write = {"operation": "write_setting", "field": "setting:11", "value": 2}
    one = (await request(hass, first, "open", entry))["session_id"]
    two = (await request(hass, second, "open", entry))["session_id"]
    first_preview = await request(
        hass, first, "preview", entry, session_id=one, **write
    )
    second_preview = await request(
        hass, second, "preview", entry, session_id=two, **write
    )
    client._client.write_gatt_char.assert_not_called()
    sending, acknowledge = asyncio.Event(), asyncio.Event()
    calls = []

    async def transport(_char, data, **kwargs):
        command = data[1:3]
        calls.append(command)
        if command == b"HW":
            client._protocol._dispatch_frame("A", b"")
        else:
            sending.set()
            await acknowledge.wait()
            client._protocol._dispatch_frame("HR", bytes.fromhex("000b00000002"))

    client._client.write_gatt_char.side_effect = transport
    pending = asyncio.create_task(
        request(
            hass,
            first,
            "execute",
            entry,
            session_id=one,
            confirmation=first_preview["confirmation"],
            **write,
        )
    )
    await asyncio.wait_for(sending.wait(), 1)
    args = {**write, "session_id": two, "confirmation": second_preview["confirmation"]}
    assert (await request(hass, second, "execute", entry, **args))["error"] == "busy"
    assert (await request(hass, second, "preview", entry, session_id=two, **write))[
        "error"
    ] == "busy"
    acknowledge.set()
    assert (await pending)["status"] == "verified"
    assert (await request(hass, second, "execute", entry, **args))[
        "error"
    ] == "invalid_confirmation"
    assert calls == [b"HW", b"HR"]
