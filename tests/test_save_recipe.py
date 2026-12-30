"""The save_recipe action changes a machine recipe and proves the result."""

from __future__ import annotations

import struct
from dataclasses import replace
from unittest.mock import AsyncMock, Mock

import pytest
import voluptuous as vol
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.melitta_barista import _async_register_services
from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.const import DOMAIN, MachineType
from custom_components.melitta_barista.protocol import MachineRecipe, RecipeComponent

STORED = MachineRecipe(
    205, 5,
    RecipeComponent(1, 1, 2, 3, 0, 1, 25, 17),
    RecipeComponent(0, 0, 0, 0, 0, 1, 0, 23),
)
CHANGED = MachineRecipe(
    205, 5,
    RecipeComponent(1, 1, 1, 2, 1, 2, 26, 17),
    STORED.component2,
)
REQUEST = {
    "recipe_id": 205, "portion1_ml": 130, "temperature1": "high",
    "blend1": "hopper_1", "intensity1": "medium", "aroma1": "intense",
}


def _setup(hass, mock_bleak_client, reads, *, ready=True):
    client = MelittaBleClient("AA:BB:CC:DD:EE:FF")
    client._connected = True
    client._client = mock_bleak_client
    client._status_connection = mock_bleak_client
    client._machine_type = MachineType.BARISTA_TS
    client._capabilities = client.brand.capabilities_for("barista_ts")
    client._protocol.has_recent_status = Mock(return_value=True)
    client._status = Mock(is_ready=ready)
    client._recipe_retries = 1
    client._protocol.read_recipe = AsyncMock(side_effect=reads)
    client._protocol.send_and_wait_ack = AsyncMock(return_value=True)
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    entry.runtime_data = client
    entity = er.async_get(hass).async_get_or_create(
        "button", DOMAIN, "save_recipe_brew", config_entry=entry,
    )
    _async_register_services(hass)
    return client, entity.entity_id


async def _save(hass, entity_id, **data):
    return await hass.services.async_call(
        DOMAIN, "save_recipe", {"entity_id": entity_id, **data},
        blocking=True, return_response=True,
    )


async def test_only_named_fields_change(hass, mock_bleak_client):
    """Type, reserved bytes and everything not named stay as stored."""
    client, entity_id = _setup(hass, mock_bleak_client, [STORED, CHANGED])

    result = await _save(hass, entity_id, **REQUEST)

    command, payload, _ = client._protocol.send_and_wait_ack.call_args.args
    assert command == "HJ"
    assert struct.unpack(">h", payload[:2])[0] == 205
    assert payload[2] == 5
    assert payload[3:11] == bytes([1, 1, 1, 2, 1, 2, 26, 17])
    assert payload[11:19] == STORED.component2.to_bytes()
    assert result["before"]["portion1_ml"] == 125
    assert result["before"]["blend1"] == "hopper_2"
    assert result["after"]["portion1_ml"] == 130
    assert result["after"]["temperature1"] == "high"
    assert client.base_recipes[205] == CHANGED


async def test_the_response_can_be_sent_back_to_restore(hass, mock_bleak_client):
    """`before` uses the field names of the action."""
    client, entity_id = _setup(
        hass, mock_bleak_client, [STORED, CHANGED, CHANGED, STORED],
    )
    before = (await _save(hass, entity_id, **REQUEST))["before"]

    await _save(hass, entity_id, **before)

    payload = client._protocol.send_and_wait_ack.call_args.args[1]
    assert payload[3:11] == STORED.component1.to_bytes()


async def test_acknowledged_but_unchanged_is_an_error(hass, mock_bleak_client):
    """An ACK alone does not prove that the machine kept the recipe."""
    client, entity_id = _setup(hass, mock_bleak_client, [STORED, STORED])

    with pytest.raises(HomeAssistantError, match="did not keep"):
        await _save(hass, entity_id, **REQUEST)
    assert client.base_recipes[205] == STORED


@pytest.mark.parametrize("reads, ready", [([None], True), ([STORED], False)])
async def test_nothing_is_written_blind_or_while_busy(
    hass, mock_bleak_client, reads, ready,
):
    client, entity_id = _setup(hass, mock_bleak_client, reads, ready=ready)

    with pytest.raises(HomeAssistantError):
        await _save(hass, entity_id, **REQUEST)
    client._protocol.send_and_wait_ack.assert_not_called()


@pytest.mark.parametrize("recipe_id", [199, 224, 313, 400])
async def test_only_machine_recipes_are_accepted(hass, mock_bleak_client, recipe_id):
    _, entity_id = _setup(hass, mock_bleak_client, [STORED])

    with pytest.raises(vol.Invalid):
        await _save(hass, entity_id, recipe_id=recipe_id, portion1_ml=130)


@pytest.mark.parametrize("event", ["busy", "disconnected", "replaced", "stale", "protocol"])
async def test_abort_if_readiness_changes_during_read(hass, mock_bleak_client, event):
    client, entity = _setup(hass, mock_bleak_client, [])
    protocol = client._protocol

    async def read(write_func, rid):
        if event == "busy":
            client._status.is_ready = False
        elif event == "disconnected":
            client._connected = False
        elif event == "replaced":
            client._client = client._status_connection = Mock(is_connected=True)
        elif event == "protocol":
            client._protocol = Mock()
        else:
            protocol.has_recent_status.return_value = False
        return STORED

    protocol.read_recipe.side_effect = read
    with pytest.raises(HomeAssistantError):
        await _save(hass, entity, **REQUEST)
    protocol.send_and_wait_ack.assert_not_called()


async def test_guard_is_checked_at_first_gatt_write(hass, mock_bleak_client):
    from custom_components.melitta_barista.protocol import CommandAborted

    client, entity = _setup(hass, mock_bleak_client, [STORED, CHANGED])

    async def ack(cmd, data, write, **kwargs):
        assert kwargs["retries"] == 1
        assert kwargs["send_guard"]()
        client._status.is_ready = False
        assert not kwargs["send_guard"]()
        with pytest.raises(CommandAborted):
            await write(b"first")
        return False

    client._protocol.send_and_wait_ack.side_effect = ack
    with pytest.raises(HomeAssistantError):
        await _save(hass, entity, **REQUEST)
    mock_bleak_client.write_gatt_char.assert_not_called()


@pytest.mark.parametrize("changes", [
    {"component1": replace(CHANGED.component1, reserve=99)},
    {"component2": replace(CHANGED.component2, blend=1)},
    {"recipe_type": 9},
])
async def test_verify_whole_record(hass, mock_bleak_client, changes):
    other = replace(CHANGED, **changes)
    client, entity = _setup(hass, mock_bleak_client, [STORED, other])
    with pytest.raises(HomeAssistantError, match="did not keep"):
        await _save(hass, entity, **REQUEST)
    assert client.base_recipes[205] == other


@pytest.mark.parametrize("fields", [
    {}, {"portion1_ml": 129}, {"portion2_ml": 1}, {"portion2_ml": False},
    {"process1": "none"}, {"process2": "milk"}, {"portion2_ml": 5},
])
async def test_bad_patch_never_writes(hass, mock_bleak_client, fields):
    client, entity = _setup(hass, mock_bleak_client, [STORED, STORED])
    with pytest.raises((vol.Invalid, HomeAssistantError)):
        await _save(hass, entity, recipe_id=205, **fields)
    client._protocol.send_and_wait_ack.assert_not_called()


@pytest.mark.parametrize("model,recipe", [(None, 205), (MachineType.BARISTA_T, 212)])
async def test_validate_model_before_read(hass, mock_bleak_client, model, recipe):
    client, entity = _setup(hass, mock_bleak_client, [STORED])
    client._machine_type = model
    with pytest.raises(HomeAssistantError):
        await _save(hass, entity, recipe_id=recipe, portion1_ml=130)
    client._protocol.read_recipe.assert_not_called()


async def test_cannot_overwrite_unknown_hopper_or_change_single_hopper(hass, mock_bleak_client):
    original = replace(STORED, component1=replace(STORED.component1, blend=0))
    client, entity = _setup(hass, mock_bleak_client, [original, STORED])
    with pytest.raises(HomeAssistantError):
        await _save(hass, entity, recipe_id=205, blend1="hopper_2")
    client._machine_type = MachineType.BARISTA_T
    client._capabilities = client.brand.capabilities_for("barista_t")
    with pytest.raises(HomeAssistantError):
        await _save(hass, entity, recipe_id=205, blend1="hopper_1")
    client._protocol.send_and_wait_ack.assert_not_called()


async def test_noop_does_not_send_hj(hass, mock_bleak_client):
    client, entity = _setup(hass, mock_bleak_client, [STORED])
    result = await _save(hass, entity, recipe_id=205, portion1_ml=125)
    assert result["before"] == result["after"]
    client._protocol.send_and_wait_ack.assert_not_called()


async def test_lost_ack_readback_can_confirm_without_resending(hass, mock_bleak_client):
    client, entity = _setup(hass, mock_bleak_client, [STORED, CHANGED])

    async def lost_ack(cmd, data, write, **kwargs):
        await write(b"first")
        client._status.is_ready = False
        await write(b"last")
        return False

    client._protocol.send_and_wait_ack.side_effect = lost_ack
    result = await _save(hass, entity, **REQUEST)
    assert result["after"]["portion1_ml"] == 130
    client._protocol.send_and_wait_ack.assert_awaited_once()
    assert mock_bleak_client.write_gatt_char.await_count == 2


async def test_preserve_unknown_hopper_on_undo(hass, mock_bleak_client):
    original = replace(STORED, component1=replace(STORED.component1, blend=0))
    changed = replace(original, component1=replace(original.component1, portion=26))
    client, entity = _setup(hass, mock_bleak_client, [original, changed, changed, original])
    result = await _save(hass, entity, recipe_id=205, portion1_ml=130)
    await _save(hass, entity, **result["before"])
    payload = client._protocol.send_and_wait_ack.call_args.args[1]
    assert payload[3:11] == original.component1.to_bytes()


async def test_model_and_profile_must_agree_for_shared_writes(hass, mock_bleak_client):
    client, entity = _setup(hass, mock_bleak_client, [STORED, CHANGED])
    client._machine_type = MachineType.BARISTA_T
    with pytest.raises(HomeAssistantError):
        await _save(hass, entity, **REQUEST)
    client._protocol.read_recipe.assert_not_called()


async def test_no_shared_write_until_status_after_action(hass, mock_bleak_client):
    client, entity = _setup(hass, mock_bleak_client, [STORED, CHANGED])
    client._protocol._last_action_ack = Mock()
    with pytest.raises(HomeAssistantError):
        await _save(hass, entity, **REQUEST)
    client._protocol.send_and_wait_ack.assert_not_called()


@pytest.mark.parametrize("after_ack", [False, True])
async def test_read_retry_never_moves_to_new_session(hass, mock_bleak_client, after_ack):
    client, entity = _setup(hass, mock_bleak_client, [])
    client._recipe_retries = 2
    old = client._protocol
    new = Mock(read_recipe=AsyncMock(return_value=STORED))

    async def read(write_func, rid):
        if after_ack and not old.send_and_wait_ack.called:
            return STORED
        client._client = Mock(is_connected=True)
        client._protocol = new
        return None

    old.read_recipe.side_effect = read
    with pytest.raises(HomeAssistantError, match="could not be verified" if after_ack else None):
        await _save(hass, entity, **REQUEST)
    new.read_recipe.assert_not_called()
    assert old.send_and_wait_ack.await_count == int(after_ack)
