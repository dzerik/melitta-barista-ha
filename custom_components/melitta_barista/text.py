"""Text platform — Melitta-only user-profile names (HA/HJ extensions)."""

from __future__ import annotations

import logging

from homeassistant.components.text import TextEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .coffee_platform.contract import CoffeeMachineClient
from .const import USER_NAME_IDS, get_user_profile_count
from .entity import RememberedSetting, MelittaLocalControl


PARALLEL_UPDATES = 0  # BLE: single connection, serialize via locks

_LOGGER = logging.getLogger("melitta_barista")


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up user-profile-name text entities (Melitta HA/HJ feature)."""
    client: CoffeeMachineClient = entry.runtime_data
    name = entry.data.get(CONF_NAME) or f"{client.brand.brand_name} Coffee Machine"

    entities: list = []
    if "HA" in client.brand.supported_extensions or "HC" in client.brand.supported_extensions:
        # Profile names + freestyle name require Melitta-style HA strings & HJ writes
        profile_count = get_user_profile_count(client.machine_type)
        entities = [
            MelittaProfileNameText(client, entry, name, profile_num)
            for profile_num in range(1, profile_count + 1)
        ]
        if "HJ" in client.brand.supported_extensions:
            entities.append(MelittaFreestyleNameText(client, entry, name))
    async_add_entities(entities)


class MelittaProfileNameText(RememberedSetting, TextEntity):
    """Text entity for a user profile name.

    Reads from the cached profile_names dict (populated at connect time)
    instead of doing BLE reads on every HA poll cycle.
    """

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_max = 64
    _attr_should_poll = False

    def __init__(
        self,
        client: CoffeeMachineClient,
        entry: ConfigEntry,
        machine_name: str,
        profile_num: int,
    ) -> None:
        self._client = client
        self._entry = entry
        self._machine_name = machine_name
        self._profile_num = profile_num
        self._name_id = USER_NAME_IDS[profile_num]
        self._attr_name = f"Profile {profile_num} Name"
        self._attr_icon = "mdi:account"

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_profile_{self._profile_num}_name"

    @property
    def native_value(self) -> str | None:
        """Return the last measured or acknowledged profile name."""
        if self._client.connected and (name := self._client.profile_names.get(self._profile_num)) is not None:
            return name
        return self._reading.get("value")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._client.add_profile_callback(self._on_profile_data_change)
        if self._client.connected:
            self._record_profile_name()

    async def async_will_remove_from_hass(self) -> None:
        self._client.remove_connection_callback(self._on_connection_change)
        self._client.remove_profile_callback(self._on_profile_data_change)

    @callback
    def _on_connection_change(self, connected: bool) -> None:
        super()._on_connection_change(connected)
        self.async_write_ha_state()

    @callback
    def _on_profile_data_change(self) -> None:
        self._record_profile_name()
        self.async_write_ha_state()

    def _record_profile_name(self) -> None:
        stamp = self._client.profile_name_read_at.get(self._profile_num)
        name = self._client.profile_names.get(self._profile_num)
        if isinstance(stamp, str) and name is not None and stamp != self._reading.get("last_read"):
            self._remember(name, observed_at=stamp)

    async def async_set_value(self, value: str) -> None:
        """Rename a profile on a connected machine."""
        if await self._write_setting(self._client.write_alpha, self._name_id, value):
            self.async_write_ha_state()


class MelittaFreestyleNameText(MelittaLocalControl, TextEntity):
    """Text entity for the freestyle recipe name."""

    _attr_has_entity_name = True
    _attr_name = "Freestyle Name"
    _attr_icon = "mdi:label-outline"
    _attr_native_max = 30
    _client_attr = "freestyle_name"

    def __init__(
        self,
        client: CoffeeMachineClient,
        entry: ConfigEntry,
        machine_name: str,
    ) -> None:
        self._client = client
        self._entry = entry
        self._machine_name = machine_name

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_freestyle_name"

    @property
    def native_value(self) -> str | None:
        return self._client.freestyle_name

    @property
    def available(self) -> bool:
        return self._client.connected

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        saved = await self.async_get_last_control_value()
        if isinstance(saved, str) and self.native_min <= len(saved) <= self.native_max:
            self._client.freestyle_name = saved
        self._client.add_connection_callback(self._on_connection_change)

    async def async_will_remove_from_hass(self) -> None:
        self._client.remove_connection_callback(self._on_connection_change)

    @callback
    def _on_connection_change(self, connected: bool) -> None:
        self.async_write_ha_state()

    async def async_set_value(self, value: str) -> None:
        self._client.freestyle_name = value
        self.async_write_ha_state()
