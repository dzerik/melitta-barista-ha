"""Switch platform — machine settings (energy saving, auto-bean, etc.)."""

from __future__ import annotations

import asyncio
import logging

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from bleak.exc import BleakError

from .ble_client import resolve_caps_from_scanner
from .coffee_platform.contract import CoffeeMachineClient
from .coffee_platform.domain import MachineCapabilities
from .const import CONF_FAMILY_OVERRIDE, DOMAIN, MELITTA_SETTING_TABLES, MachineType, get_user_profile_count
from .entity import MelittaDeviceMixin


PARALLEL_UPDATES = 0  # BLE: single connection, serialize via locks

_LOGGER = logging.getLogger("melitta_barista")

def _switch_definition(row: dict) -> dict:
    """Translate a switch setting row into a Home Assistant entity definition."""
    return {
        "id": row["id"],
        "name": row["name"],
        "icon": row["icon"],
        "category": EntityCategory.CONFIG,
        "ts_only": row["ts_only"],
    }


SWITCH_DEFINITIONS: list[dict] = [
    _switch_definition(row)
    for row in MELITTA_SETTING_TABLES
    if row["control"] == "switch"
]


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up switch entities for the configured coffee machine."""
    client: CoffeeMachineClient = entry.runtime_data
    name = entry.data.get(CONF_NAME) or f"{client.brand.brand_name} Coffee Machine"

    caps = client.capabilities or resolve_caps_from_scanner(
        hass, entry.data.get(CONF_ADDRESS, ""), client.brand,
        entry.options.get(CONF_FAMILY_OVERRIDE),
    )

    def disable_unsupported(resolved: MachineCapabilities | None) -> frozenset[int]:
        """Preserve stale IDs while disabling controls absent from this model."""
        excluded = resolved.unsupported_generic_setting_ids if resolved else frozenset()
        registry = er.async_get(hass)
        for setting_id in excluded:
            entity_id = registry.async_get_entity_id(
                "switch", DOMAIN, f"{client.address}_switch_{setting_id}",
            )
            old = registry.async_get(entity_id) if entity_id else None
            if old is not None and old.config_entry_id == entry.entry_id and old.disabled_by is None:
                registry.async_update_entity(entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION)
        return excluded

    excluded = disable_unsupported(caps)

    @callback
    def on_connected(connected: bool) -> None:
        """Apply model exclusions after a late capability resolution."""
        if connected and client.capabilities is not None:
            disable_unsupported(client.capabilities)

    client.add_connection_callback(on_connected)
    entry.async_on_unload(lambda: client.remove_connection_callback(on_connected))

    definitions = SWITCH_DEFINITIONS + [
        _switch_definition(row) for row in client.brand.additional_generic_settings
        if row["control"] == "switch"
    ]
    entities = [
        MelittaSettingSwitch(client, entry, name, defn)
        for defn in definitions
        if int(defn["id"]) not in excluded and not (
            defn["ts_only"]
            and client.machine_type == MachineType.BARISTA_T
        )
    ]

    # Profile activity switches (profiles 1..N) — Melitta-specific.
    if "HC" in client.brand.supported_extensions:
        profile_count = get_user_profile_count(client.machine_type)
        for i in range(1, profile_count + 1):
            entities.append(MelittaProfileActivitySwitch(client, entry, name, i))

    async_add_entities(entities)


class MelittaSettingSwitch(MelittaDeviceMixin, SwitchEntity):
    """Switch entity for a boolean machine setting."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        client: CoffeeMachineClient,
        entry: ConfigEntry,
        machine_name: str,
        defn: dict,
    ) -> None:
        self._client = client
        self._entry = entry
        self._machine_name = machine_name
        self._setting_id: int = defn["id"]
        self._attr_name = defn["name"]
        self._attr_icon = defn["icon"]
        self._attr_entity_category = defn.get("category")
        self._attr_is_on: bool | None = None

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_switch_{self._setting_id}"

    @property
    def available(self) -> bool:
        """Hide a generic control when the resolved model cannot serve its register."""
        return self._client.connected and bool(self._client.brand.can_read_setting(
            self._client.capabilities, self._setting_id,
        ))

    async def async_added_to_hass(self) -> None:
        """Subscribe to reconnects and load the current value if already connected."""
        self._client.add_connection_callback(self._on_connection_change)
        if self._client.connected:
            await self._async_read_value()

    async def async_will_remove_from_hass(self) -> None:
        self._client.remove_connection_callback(self._on_connection_change)

    @callback
    def _on_connection_change(self, connected: bool) -> None:
        if connected:
            self.hass.async_create_task(self._async_read_value())
        self.async_write_ha_state()

    async def _async_read_value(self) -> None:
        """Read setting from the machine (once on connect)."""
        try:
            value = await self._client.read_setting(self._setting_id)
            if value is not None:
                self._attr_is_on = value != 0
                self.async_write_ha_state()
        except (BleakError, OSError, asyncio.TimeoutError):
            _LOGGER.debug("Failed to read setting %d", self._setting_id)

    async def async_turn_on(self, **kwargs) -> None:
        """Change a supported boolean setting without sending unsupported writes."""
        if not self.available:
            raise ServiceValidationError("This setting is unavailable for the current machine")
        if await self._client.write_setting(self._setting_id, 1):
            self._attr_is_on = True
            self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        """Change a supported boolean setting without sending unsupported writes."""
        if not self.available:
            raise ServiceValidationError("This setting is unavailable for the current machine")
        if await self._client.write_setting(self._setting_id, 0):
            self._attr_is_on = False
            self.async_write_ha_state()


class MelittaProfileActivitySwitch(MelittaDeviceMixin, SwitchEntity):
    """Switch to enable/disable a user profile."""

    _attr_has_entity_name = True
    _attr_icon = "mdi:account-check"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_should_poll = False

    def __init__(
        self,
        client: CoffeeMachineClient,
        entry: ConfigEntry,
        machine_name: str,
        profile_id: int,
    ) -> None:
        self._client = client
        self._entry = entry
        self._machine_name = machine_name
        self._profile_id = profile_id
        self._attr_name = f"Profile {profile_id} Active"
        self._attr_is_on: bool | None = None

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_profile_{self._profile_id}_activity"

    @property
    def available(self) -> bool:
        return self._client.connected

    async def async_added_to_hass(self) -> None:
        self._client.add_connection_callback(self._on_connection_change)

    async def async_will_remove_from_hass(self) -> None:
        self._client.remove_connection_callback(self._on_connection_change)

    @callback
    def _on_connection_change(self, connected: bool) -> None:
        if connected:
            self.hass.async_create_task(self._async_read_value())
        self.async_write_ha_state()

    async def _async_read_value(self) -> None:
        """Read profile activity from the machine (once on connect)."""
        try:
            value = await self._client.read_profile_activity(self._profile_id)
            if value is not None:
                self._attr_is_on = value != 0
                self.async_write_ha_state()
        except (BleakError, OSError, asyncio.TimeoutError):
            _LOGGER.debug("Failed to read activity for profile %d", self._profile_id)

    async def async_turn_on(self, **kwargs) -> None:
        try:
            if await self._client.write_profile_activity(self._profile_id, 1):
                self._attr_is_on = True
                self.async_write_ha_state()
        except (BleakError, OSError, asyncio.TimeoutError):
            _LOGGER.exception("Failed to enable profile %d", self._profile_id)

    async def async_turn_off(self, **kwargs) -> None:
        try:
            if await self._client.write_profile_activity(self._profile_id, 0):
                self._attr_is_on = False
                self.async_write_ha_state()
        except (BleakError, OSError, asyncio.TimeoutError):
            _LOGGER.exception("Failed to disable profile %d", self._profile_id)
