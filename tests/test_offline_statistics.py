"""Last measured statistics survive disconnection, reload and partial refreshes (#89)."""

from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.util import dt as dt_util
from homeassistant.exceptions import ServiceValidationError

from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.melitta_barista._stat_history import statistics_store
from custom_components.melitta_barista.brands import get_profile
from custom_components.melitta_barista.const import DOMAIN
from tests import MOCK_ADDRESS, MOCK_CONFIG_DATA
from tests.test_sensor import _mock_client, _setup_integration


def _client():
    client = _mock_client()
    client.profile_name_read_at = {}
    client.my_coffee_read_at = {}
    client.read_profile_activity = AsyncMock(return_value=None)
    client.read_setting = AsyncMock(return_value=None)
    return client


def _entry(brand):
    return MockConfigEntry(domain=DOMAIN, version=3, data={**MOCK_CONFIG_DATA, "brand": brand})


def _state(hass, suffix, domain="sensor"):
    entity_id = er.async_get(hass).async_get_entity_id(domain, DOMAIN, f"{MOCK_ADDRESS}_{suffix}")
    assert entity_id is not None
    return hass.states.get(entity_id)


def _connect(client, connected):
    client.connected = connected
    for call in client.add_connection_callback.call_args_list:
        cb = call.args[0]
        if cb.__module__.endswith((".sensor", "._brand_stats", ".select", ".number", ".switch", ".binary_sensor", ".text")) or cb.__name__ == "remember_machine":
            cb(connected)


async def _restart_offline(hass, entry, client):
    assert await hass.config_entries.async_unload(entry.entry_id)
    offline = _client()
    offline.brand = client.brand
    offline.connected = False
    offline.capabilities = None
    offline.total_cups = None
    offline.cup_counters = {}
    offline.firmware_version = None
    offline.serial_number = None
    offline.features = None
    offline.my_coffee_slots = None
    offline.my_coffee_names = {}
    offline.write_setting = AsyncMock(return_value=True)
    offline.read_profile_activity = AsyncMock(return_value=None)
    offline.read_statistic = AsyncMock(return_value=None)
    with (
        patch("custom_components.melitta_barista.MelittaBleClient", return_value=offline),
        patch("custom_components.melitta_barista.bluetooth.async_ble_device_from_address", return_value=None),
        patch("custom_components.melitta_barista.bluetooth.async_register_callback", return_value=lambda: None),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return offline


async def test_nivona_offline_restart_and_partial_reconnect(hass):
    entry = _entry("nivona")
    client = _client()
    client.brand = get_profile("nivona")
    client.capabilities = client.brand.capabilities_for_dis_model({"model": "NICR 795"})
    readings = {213: 4827, 601: 1, 620: 347, 621: 0}
    client.read_statistic = AsyncMock(side_effect=readings.get)
    await _setup_integration(hass, entry, client)
    expected = {"total_beverages": "4827", "frother_clean_percent": "347", "frother_clean_warning": "0"}
    def snapshot(key):
        state = _state(hass, f"stat_{key}")
        return state.state, state.attributes["last_read"]

    assert _state(hass, "stat_descale_warning").attributes["care_action_due"] == "descaling"
    assert "care_action_due" not in _state(hass, "stat_frother_clean_percent").attributes
    before = {key: snapshot(key) for key in expected}
    assert {key: result[0] for key, result in before.items()} == expected
    _connect(client, False)
    assert {key: snapshot(key) for key in expected} == before
    assert _state(hass, "connection").state == "Disconnected"
    assert _state(hass, "state").state == "unavailable"

    offline = await _restart_offline(hass, entry, client)
    assert {key: snapshot(key) for key in expected} == before
    offline.read_statistic.assert_not_awaited()
    for key, section in (("total_beverages", "stats"), ("frother_clean_warning", "care")):
        attrs = _state(hass, f"stat_{key}").attributes
        assert (attrs["reading_entry_id"], attrs["reading_section"]) == (entry.entry_id, section)

    assert _state(hass, "stat_total_beverages").attributes["reading_key"] == "total_coffee_brews"
    offline.capabilities = client.capabilities
    offline.read_statistic.side_effect = lambda register: 0 if register in (213, 601) else None
    _connect(offline, True)
    await hass.async_block_till_done()
    assert "care_action_due" not in _state(hass, "stat_descale_warning").attributes
    assert snapshot("total_beverages")[0] == "0"
    assert snapshot("total_beverages")[1] > before["total_beverages"][1]
    assert snapshot("frother_clean_warning") == before["frother_clean_warning"]
    assert snapshot("frother_clean_percent") == before["frother_clean_percent"]


async def test_melitta_total_with_partial_recipe_read_and_offline_restart(hass):
    entry = _entry("melitta")
    client = _client()
    client.total_cups = None
    client.cup_counters = {}
    await _setup_integration(hass, entry, client)

    def publish(total, counters):
        client.total_cups, client.cup_counters = total, counters
        for call in client.add_cups_callback.call_args_list:
            call.args[0]()

    publish(12, {"Espresso": 4, "Latte": 3})
    stamp = _state(hass, "total_cups").attributes["last_read"]
    publish(None, {"Latte": 0})
    _connect(client, False)
    for restart in (False, True):
        if restart:
            await _restart_offline(hass, entry, client)
        state = _state(hass, "total_cups")
        assert state.state == "12"
        assert state.attributes["last_read"] == stamp
        assert state.attributes["Espresso"] == 4
        assert "Latte" not in state.attributes
    await hass.config_entries.async_remove(entry.entry_id)
    assert await statistics_store(hass, entry.entry_id).async_load() is None


async def test_restored_model_specific_stat_is_retired_after_identification(hass):
    entry = _entry("nivona")
    client = _client()
    client.brand = get_profile("nivona")
    client.capabilities = client.brand.capabilities_for_dis_model({"model": "NICR 778"})
    client.read_statistic = AsyncMock(side_effect=lambda reg: 1 if reg == 642 else None)
    await _setup_integration(hass, entry, client)
    assert _state(hass, "stat_care_flag_642").state == "1"
    offline = await _restart_offline(hass, entry, client)
    assert _state(hass, "stat_care_flag_642").state == "1"
    offline.capabilities = client.brand.capabilities_for_dis_model({"model": "NICR 779"})
    _connect(offline, True)
    await hass.async_block_till_done()
    assert _state(hass, "stat_care_flag_642").state == "unavailable"
    assert 642 not in [call.args[0] for call in offline.read_statistic.await_args_list]


async def test_settings_slots_and_identity_across_cold_start(hass):
    entry = _entry("nivona")
    client = _client()
    client.brand = get_profile("nivona")
    client.capabilities = client.brand.capabilities_for_dis_model({"model": "NICR 970"})
    client.firmware_version = "test-fw"
    client.serial_number = "970-test"
    client.features = None
    client.read_setting.side_effect = {102: 2, 111: 0, 16: 0}.get
    client.read_statistic = AsyncMock(return_value=None)
    client.my_coffee_names = {0: "Morning"}
    client.my_coffee_slots = [{"enabled": 2, "coffee_amount": 400, "strength": 0}]
    client.my_coffee_read_at = {(0, field): dt_util.utcnow().isoformat() for field in client.my_coffee_slots[0]}
    await _setup_integration(hass, entry, client)
    for call in client.add_mycoffee_callback.call_args_list:
        call.args[0]()
    watched = [
        ("select", "setting_water_hardness"), ("number", "brand_setting_111"),
        ("switch", "switch_16"), ("sensor", "mycoffee_slot_0_coffee_amount"),
        ("sensor", "mycoffee_slot_0_strength"), ("sensor", "firmware"), ("sensor", "serial"),
    ]
    def values():
        states = [_state(hass, suffix, domain) for domain, suffix in watched]
        return [(s.state, s.attributes["last_read"]) for s in states]

    before = values()
    assert before[0][0] not in ("unknown", "unavailable")
    assert float(before[1][0]) == 0
    assert before[2][0] == "off"
    assert before[4][0] == "0"
    assert before[5][0] == "test-fw"
    assert before[6][0] == "970-test"
    amounts = _state(hass, "mycoffee_slot_0_coffee_amount")
    assert amounts.attributes["unit_of_measurement"] == "mL"
    assert amounts.attributes["raw_value"] == 400
    assert amounts.attributes["recipe_name"] == "Morning"

    _connect(client, False)
    assert values() == before
    offline = await _restart_offline(hass, entry, client)
    assert values() == before
    for (domain, suffix), section in zip(watched, ("settings", "settings", "settings", "mycoffee", "mycoffee", "identity", "identity"), strict=True):
        attrs = _state(hass, suffix, domain).attributes
        assert (attrs["reading_entry_id"], attrs["reading_section"]) == (entry.entry_id, section)
    assert _state(hass, "mycoffee_slot_0_coffee_amount").attributes["raw_value"] == 400
    assert _state(hass, "mycoffee_slot_0_coffee_amount").attributes["recipe_name"] == "Morning"
    assert _state(hass, "mycoffee_slot_0_coffee_amount").attributes["mycoffee_slot"] == 0
    assert _state(hass, "mycoffee_slot_0_coffee_amount").attributes["reading_key"] == "coffee_amount"
    for suffix in ("state", "activity", "progress", "manipulation"):
        assert _state(hass, suffix).state == "unavailable"
    assert _state(hass, "awaiting_confirmation", "binary_sensor").state == "unavailable"

    for domain, suffix, service, data in [
        ("number", "brand_setting_111", "set_value", {"value": 4}),
        ("select", "setting_water_hardness", "select_option", {"option": before[0][0]}),
        ("switch", "switch_16", "turn_on", {}),
    ]:
        entity_id = _state(hass, suffix, domain).entity_id
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(domain, service, {"entity_id": entity_id, **data}, blocking=True)
    # BLE is up, but the model handshake and connection callbacks are still pending.
    offline.connected = True
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": _state(hass, "switch_16", "switch").entity_id}, blocking=True,
        )
    offline.write_setting.assert_not_awaited()
    offline.read_setting.assert_not_awaited()
    offline.read_statistic.assert_not_awaited()

    offline.capabilities = client.capabilities
    offline.read_setting.side_effect = {111: 7}.get
    _connect(offline, True)
    await hass.async_block_till_done()
    assert float(_state(hass, "brand_setting_111", "number").state) == 7
    assert values()[0] == before[0]
    offline.my_coffee_slots = [{"strength": 3}]
    offline.my_coffee_read_at = {(0, "strength"): dt_util.utcnow().isoformat()}
    for call in offline.add_mycoffee_callback.call_args_list:
        call.args[0]()
    assert values()[3] == before[3]
    assert values()[4][0] == "3"

    num = _state(hass, "brand_setting_111", "number")
    await hass.services.async_call("number", "set_value", {"entity_id": num.entity_id, "value": 8}, blocking=True)
    offline.write_setting.assert_awaited_once_with(111, 8)
    written = _state(hass, "brand_setting_111", "number")
    assert float(written.state) == 8
    assert written.attributes["last_read"] == num.attributes["last_read"]
    assert written.attributes["last_write"] >= num.attributes["last_read"]

    async def disconnect_before_ack(*args):
        _connect(offline, False)
        return True

    offline.write_setting.side_effect = disconnect_before_ack
    await hass.services.async_call("number", "set_value", {"entity_id": num.entity_id, "value": 9}, blocking=True)
    disconnected = _state(hass, "brand_setting_111", "number")
    assert disconnected.state == written.state
    assert disconnected.attributes["last_write"] == written.attributes["last_write"]


async def test_melitta_profile_and_firmware_specific_timer_survive_restart(hass):
    entry = _entry("melitta")
    client = _client()
    client.firmware_version = "02590021007"
    client.profile_names[1] = "Anna"
    observed = "2026-01-15T12:05:07+00:00"
    client.profile_name_read_at[1] = observed
    client.read_profile_activity.side_effect = {1: 0}.get
    client.read_setting.side_effect = {13: 5}.get
    await _setup_integration(hass, entry, client)
    for call in client.add_connection_callback.call_args_list:
        cb = call.args[0]
        if cb.__qualname__.startswith("MelittaProfileActivitySwitch."):
            cb(True)
    await hass.async_block_till_done()

    def snapshot():
        return [(s.state, s.attributes["last_read"]) for s in (
            _state(hass, "profile_1_name", "text"),
            _state(hass, "profile_1_activity", "switch"),
            _state(hass, "setting_auto_off_after", "select"),
        )]

    before = snapshot()
    assert before[0] == ("Anna", observed)
    assert [s for s, _ in before] == ["Anna", "off", "Off"]
    _connect(client, False)
    assert snapshot() == before
    offline = await _restart_offline(hass, entry, client)
    assert snapshot() == before
    offline.write_alpha = AsyncMock(return_value=True)
    name = _state(hass, "profile_1_name", "text")
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call("text", "set_value", {"entity_id": name.entity_id, "value": "Bob"}, blocking=True)
    offline.write_alpha.assert_not_awaited()
    assert snapshot() == before


async def test_filter_label_update_preserves_reading_but_not_changed_decode(hass):
    from dataclasses import replace
    from custom_components.melitta_barista._stat_history import StatisticHistory

    history = StatisticHistory(hass, "updated_label", "nivona")
    brand = get_profile("nivona")
    old = next(row for row in brand.capabilities_for("79x").stats if row.stat_id == 641)
    current = next(row for row in brand.capabilities_for_dis_model({"model": "NICR 795"}).stats if row.stat_id == 641)
    history.family = "79x"
    history.stats = {old: (1, "2026-12-19T12:00:00Z")}
    history.select_profile("79x", (current,))
    assert history.stats == {current: (1, "2026-12-19T12:00:00Z")}
    history.select_profile("79x", (replace(current, value_mask=1),))
    assert history.stats == {}
