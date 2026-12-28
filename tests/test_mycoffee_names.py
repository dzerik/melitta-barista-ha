"""Owner-programmed MyCoffee labels on the NICR 960 and 970."""

import logging
import struct
from unittest.mock import AsyncMock, MagicMock, call

import pytest
from bleak.exc import BleakError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_component import EntityComponent
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.brands.nivona import NivonaProfile
from custom_components.melitta_barista.button import NivonaBrewMyCoffeeButton
from custom_components.melitta_barista.const import DOMAIN, MachineProcess
from custom_components.melitta_barista.protocol import AlphanumericValue, MachineStatus, MelittaProtocol
from tests import MOCK_ADDRESS, MOCK_CONFIG_DATA


def _client(model):
    profile = NivonaProfile()
    client = MelittaBleClient(MOCK_ADDRESS, brand=profile)
    client._capabilities = (
        profile.capabilities_for_model(model + "698000000000") if model
        else profile.capabilities_for("900-light")
    )
    client._connected = True
    client._client = MagicMock(is_connected=True)
    client._status = MachineStatus(process=MachineProcess.READY)
    return client


@pytest.mark.parametrize("name", ["ФЛЭТ", "АМЕРИКАНО", "Cappu Bu", "☕ Кофе", "A" * 32])
async def test_utf16_label_uses_matching_register_and_preserves_characters(name):
    protocol = MelittaProtocol(brand=NivonaProfile(), frame_timeout=0.1)

    async def respond(_chunk):
        for register, label in [(20202, "Wrong slot"), (20302, name)]:
            data = struct.pack(">h", register) + label.encode("utf-16-le").ljust(64, b"\0")
            protocol.on_ble_data(protocol.build_frame("HA", data, include_key_prefix=False))

    assert await protocol.read_alphanumeric(respond, 20302, utf16_le=True) == name


@pytest.mark.parametrize("blob", [
    b"\x00" * 64, b"O\x00K", b"\x00\xd8", b"A\x00" * 33, "X\nY".encode("utf-16-le"),
])
def test_invalid_or_empty_label_omitted(blob):
    assert AlphanumericValue.from_payload(b"\x4e\x22" + blob, utf16_le=True) is None


def test_utf16_label_ends_at_first_aligned_nul_even_with_unused_garbage():
    blob = b"\xff\xfe" + "AФ".encode("utf-16-le") + b"\0\0\x00\xd8"
    value = AlphanumericValue.from_payload(b"\x4e\x22" + blob, utf16_le=True)
    assert value.value == "AФ"


@pytest.mark.parametrize("model, reads_labels", [
    ("960", True), ("970", True), ("965", False), ("795", False), (None, False),
])
async def test_only_confirmed_owner_slots_read_names_and_failures_keep_parameters(model, reads_labels):
    client = _client(model)
    flags = {20000: 2, 20100: 1, 20200: 2, 20300: 2}
    client._protocol.read_numerical = AsyncMock(side_effect=lambda _, reg: flags.get(reg, 0))
    read = client._protocol.read_alphanumeric = AsyncMock(side_effect=["ФЛЭТ", BleakError(), None])
    assert await client.read_mycoffee_slots()
    assert client.my_coffee_read_at.keys() == {
        (slot, key) for slot, fields in enumerate(client.my_coffee_slots) for key in fields
    }
    assert client.my_coffee_slots[2]["enabled"] == 2
    assert client.my_coffee_slots[2]["coffee_amount"] == 0
    if reads_labels:
        assert read.await_args_list == [
            call(client._write_ble, reg, utf16_le=True, timeout=3.0) for reg in (20002, 20202, 20302)
        ]
        assert client.my_coffee_names == {0: "ФЛЭТ"}
    else:
        read.assert_not_awaited()
        assert client.my_coffee_names == {}


async def test_connection_changed_during_read_discards_partial_snapshot():
    client = _client("970")
    client._protocol.read_numerical = AsyncMock(return_value=2)

    async def replaced(*args, **kwargs):
        client._client = MagicMock(is_connected=True)
        return "Stale"

    client._protocol.read_alphanumeric = AsyncMock(side_effect=replaced)
    assert not await client.read_mycoffee_slots()
    client._protocol.read_alphanumeric.assert_awaited_once()
    assert client.my_coffee_names == {}
    assert client.my_coffee_read_at == {}
    assert client.my_coffee_slots is None


async def test_slot_button_preserves_identity_and_ha_name_when_label_changes(hass):
    client = _client("970")
    client._my_coffee_names = {3: "Cappu Bu"}
    client._my_coffee_slots = [{}, {}, {}, {"enabled": 2}]
    entry = MockConfigEntry(domain=DOMAIN, data=MOCK_CONFIG_DATA)
    button = NivonaBrewMyCoffeeButton(client, entry, "Nivona", 3)
    component = EntityComponent(logging.getLogger(__name__), "button", hass)
    await component.async_add_entities([button])
    entity_id = button.entity_id
    registry = er.async_get(hass)
    assert entity_id == "button.brew_mycoffee_slot_4"
    assert registry.async_get(entity_id).unique_id == f"{MOCK_ADDRESS}_brew_mycoffee_slot_3"
    assert hass.states.get(entity_id).attributes["friendly_name"].endswith("Brew Cappu Bu")

    client._protocol.read_numerical = AsyncMock(side_effect=lambda _, reg: 2 if reg == 20300 else 1)
    client._protocol.read_alphanumeric = AsyncMock(return_value="ФЛЭТ")
    assert await client.read_mycoffee_slots()
    await hass.async_block_till_done()
    state = hass.states.get(entity_id)
    assert state.attributes["friendly_name"].endswith("Brew ФЛЭТ")
    assert state.attributes["recipe_name"] == "ФЛЭТ"
    assert state.attributes["mycoffee_slot"] == 3
    assert state.attributes["mycoffee_entry_id"] == entry.entry_id
    assert registry.async_get(entity_id).original_name == "Brew ФЛЭТ"

    registry.async_update_entity(entity_id, name="Kitchen button")
    await hass.async_block_till_done()
    client._protocol.read_alphanumeric.return_value = None
    assert await client.read_mycoffee_slots()
    await hass.async_block_till_done()
    state = hass.states.get(entity_id)
    assert "recipe_name" not in state.attributes
    assert state.attributes["friendly_name"] == "Kitchen button"
    assert registry.async_get(entity_id).original_name == "Brew MyCoffee slot 4"
    await button.async_remove()
    assert not client._mycoffee_callbacks
