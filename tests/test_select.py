"""Tests for select platform entities."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.melitta_barista.const import DOMAIN, RecipeId

from . import MOCK_ADDRESS, MOCK_CONFIG_DATA


def _mock_client():
    client = MagicMock()
    client.address = MOCK_ADDRESS
    client.connected = True
    client.status = None
    client.firmware_version = "1.0.0"
    client.machine_type = None
    client.model_name = "Melitta Barista"
    client.selected_recipe = None
    client.active_profile = 0
    client.set_ble_device = MagicMock()
    client.add_status_callback = MagicMock()
    client.add_connection_callback = MagicMock()
    client.connect = AsyncMock(return_value=True)
    client.disconnect = AsyncMock()
    client.read_recipe = AsyncMock(return_value=None)
    client.base_recipes = {}
    client.recipe_cache_generation = 0
    client.start_polling = MagicMock()
    client.profile_names = {0: "My Coffee"}
    client.directkey_recipes = {}
    # Brand profile mock (Melitta default — supports HC/HJ)
    client.brand = MagicMock()
    client.brand.brand_slug = "melitta"
    client.brand.brand_name = "Melitta"
    client.brand.supported_extensions = frozenset({"HC", "HJ"})
    # Real capabilities + scalar cache generation: these feed the
    # connection sensor's contract fingerprint (json-serialized scalars,
    # UI Contract v1 spec 5.1) - a MagicMock is not serializable.
    from custom_components.melitta_barista.brands import MelittaProfile  # noqa: PLC0415
    client.capabilities = MelittaProfile().capabilities_for("barista_ts")
    return client


@pytest.fixture
def mock_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data=MOCK_CONFIG_DATA,
        unique_id="aabbccddeeff",
    )


async def _setup_integration(hass, mock_entry, client):
    mock_entry.add_to_hass(hass)
    with (
        patch(
            "custom_components.melitta_barista.MelittaBleClient",
            return_value=client,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_ble_device_from_address",
            return_value=None,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_register_callback",
            return_value=lambda: None,
        ),
    ):
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()


async def test_recipe_select_created(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test recipe select entity is created."""
    client = _mock_client()
    await _setup_integration(hass, mock_entry, client)

    selects = hass.states.async_all("select")
    assert len(selects) >= 1
    recipe_select = [s for s in selects if "recipe" in s.entity_id]
    assert len(recipe_select) == 1


async def test_recipe_select_has_options(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test recipe select has all recipe options."""
    client = _mock_client()
    await _setup_integration(hass, mock_entry, client)

    recipe_select = [s for s in hass.states.async_all("select") if "recipe" in s.entity_id][0]
    options = recipe_select.attributes.get("options", [])

    # Should have all 24 recipes (machine_type=None returns all)
    assert len(options) == 24
    assert "Espresso" in options
    assert "Cappuccino" in options
    assert "Hot Water" in options


async def test_recipe_select_option(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test selecting a recipe option."""
    client = _mock_client()
    await _setup_integration(hass, mock_entry, client)

    recipe_select = [s for s in hass.states.async_all("select") if "recipe" in s.entity_id][0]

    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": recipe_select.entity_id, "option": "Espresso"},
        blocking=True,
    )
    await hass.async_block_till_done()

    # Client should have selected_recipe set
    assert client.selected_recipe == RecipeId.ESPRESSO

    state = hass.states.get(recipe_select.entity_id)
    assert state.state == "Espresso"


def test_recipe_select_marks_recipes_unrecorded() -> None:
    """The bulk recipe table must be excluded from the recorder (#13)."""
    from custom_components.melitta_barista.select import MelittaRecipeSelect

    assert "recipes" in MelittaRecipeSelect._unrecorded_attributes


def test_profile_select_marks_directkey_unrecorded() -> None:
    """The DirectKey recipe table must be excluded from the recorder (#13)."""
    from custom_components.melitta_barista.select import MelittaProfileSelect

    assert "directkey_recipes" in MelittaProfileSelect._unrecorded_attributes


def _blend_unique_ids(hass) -> list[str]:
    """Unique IDs of freestyle bean-hopper selects in the entity registry."""
    from homeassistant.helpers import entity_registry as er

    reg = er.async_get(hass)
    return [
        e.unique_id
        for e in reg.entities.values()
        if e.domain == "select" and "_freestyle_blend_" in e.unique_id
    ]


async def test_blend_selects_created_for_dual_hopper(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Both bean-hopper selects appear on a dual-hopper Barista TS (#31)."""
    from custom_components.melitta_barista.const import MachineType

    client = _mock_client()
    client.machine_type = MachineType.BARISTA_TS
    await _setup_integration(hass, mock_entry, client)

    assert len(_blend_unique_ids(hass)) == 2


async def test_blend_selects_created_for_unknown_type(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """When the type is not yet known, show the selects (mirror TS_ONLY gate)."""
    client = _mock_client()  # machine_type = None
    await _setup_integration(hass, mock_entry, client)

    assert len(_blend_unique_ids(hass)) == 2


async def test_blend_selects_hidden_for_single_hopper(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Single-hopper Barista T has no second hopper → no bean-hopper selects."""
    from custom_components.melitta_barista.const import MachineType

    client = _mock_client()
    client.machine_type = MachineType.BARISTA_T
    await _setup_integration(hass, mock_entry, client)

    assert _blend_unique_ids(hass) == []


@pytest.mark.parametrize(
    ("key", "register", "options"),
    [
        ("auto_off_after", 13, ["9 min", "30 min", "1 h", "4 h", "8 h", "16 h"]),
        ("energy_saving", 12, ["3 min", "30 min", "1 h", "2 h", "4 h"]),
    ],
)
async def test_melitta_power_timer_reads_and_writes_presets(hass, mock_entry, key, register, options):
    client = _mock_client()
    client.firmware_version = "02590029014"
    client.read_setting = AsyncMock(side_effect=lambda setting_id: 4 if setting_id == register else None)
    client.write_setting = AsyncMock(return_value=True)
    await _setup_integration(hass, mock_entry, client)

    state = next((s for s in hass.states.async_all("select") if s.entity_id.endswith("_" + key)), None)
    assert state is not None
    assert state.state == options[4]
    assert state.attributes["options"] == options
    for code, label in enumerate(options):
        await hass.services.async_call("select", "select_option", {"entity_id": state.entity_id, "option": label}, blocking=True)
        client.write_setting.assert_awaited_with(register, code)
        assert hass.states.get(state.entity_id).state == label
    client.write_setting.return_value = False
    await hass.services.async_call("select", "select_option", {"entity_id": state.entity_id, "option": options[0]}, blocking=True)
    assert hass.states.get(state.entity_id).state == options[-1]


@pytest.mark.parametrize(("firmware", "last_option"), [
    ("02590021007", "Off"), ("02590021008", "16 h"), (None, None),
])
async def test_auto_off_firmware_dependent_code(hass, mock_entry, firmware, last_option):
    client = _mock_client()
    client.firmware_version = firmware
    client.read_setting = AsyncMock(side_effect=lambda setting_id: 5 if setting_id == 13 else None)
    await _setup_integration(hass, mock_entry, client)
    state = next((s for s in hass.states.async_all("select") if s.entity_id.endswith("_auto_off_after")), None)
    assert state is not None
    assert state.state == (last_option or "unknown")
    assert state.attributes["options"][5:] == ([last_option] if last_option else [])


@pytest.mark.parametrize("register,value", [(13, 60), (13, -1), (12, 5), (12, 1.5)])
def test_melitta_rejects_invalid_power_timer_codes(register, value):
    from custom_components.melitta_barista.brands import MelittaProfile
    with pytest.raises(ValueError):
        MelittaProfile.validate_setting(None, register, value)


async def test_auto_off_options_refresh_on_existing_entity_after_reconnect(hass, mock_entry):
    client = _mock_client()
    client.firmware_version = None
    client.read_setting = AsyncMock(side_effect=lambda setting_id: 5 if setting_id == 13 else None)
    client.write_setting = AsyncMock(return_value=True)
    await _setup_integration(hass, mock_entry, client)

    state = next(s for s in hass.states.async_all("select") if s.entity_id.endswith("_auto_off_after"))
    assert state.state == "unknown"
    from custom_components.melitta_barista.select import MelittaTimerSelect

    reconnect = next(
        callback for (callback,), _ in client.add_connection_callback.call_args_list
        if isinstance(getattr(callback, "__self__", None), MelittaTimerSelect)
        and callback.__self__.unique_id.endswith("_auto_off_after")
    )
    for firmware, option, offline in (("02590021007", "Off", "unavailable"), ("02590029014", "16 h", "Off")):
        client.connected = False
        reconnect(False)
        assert hass.states.get(state.entity_id).state == offline
        client.firmware_version = firmware
        client.connected = True
        reconnect(True)
        await hass.async_block_till_done()
        updated = hass.states.get(state.entity_id)
        assert updated.state == option
        assert updated.attributes["options"][-1] == option
        await hass.services.async_call(
            "select", "select_option", {"entity_id": state.entity_id, "option": option},
            blocking=True,
        )
        client.write_setting.assert_awaited_with(13, 5)
