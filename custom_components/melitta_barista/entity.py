"""Base entity mixin — device_info shared across all coffee-machine entities."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TypeVar

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.restore_state import ExtraStoredData, RestoreEntity

from .coffee_platform.contract import CoffeeMachineClient
from ._stat_history import entry_history
from .const import DOMAIN


_SettingValue = TypeVar("_SettingValue", int, str)


class MelittaDeviceMixin:
    """Mixin providing common device_info for all brand entities.

    Manufacturer and model are read at runtime from the active
    ``BrandProfile`` + ``MachineCapabilities`` so Melitta-configured
    entries display as "Melitta" and Nivona-configured ones as "Nivona"
    — the class name is kept as ``MelittaDeviceMixin`` only for
    historical compatibility with earlier releases.
    """

    _client: CoffeeMachineClient
    _machine_name: str

    def _reading_source(self, section: str) -> dict[str, str]:
        """Identify confirmed readings independently of entity names and the BLE session."""
        return {"reading_entry_id": self._entry.entry_id, "reading_section": section}

    @property
    def device_info(self) -> DeviceInfo:
        brand = getattr(self._client, "brand", None)
        # If brand is missing we have a bootstrap bug — fall back to a
        # neutral label rather than mislabelling the device.
        manufacturer_name = brand.brand_name if brand is not None else "Coffee Machine"
        return DeviceInfo(
            identifiers={(DOMAIN, self._client.address)},
            name=self._machine_name,
            manufacturer=manufacturer_name,
            model=self._client.model_name,
            sw_version=self._client.firmware_version,
        )


class RememberedSetting(MelittaDeviceMixin):
    """Keep the last observed machine setting separate from permission to write."""

    _unrecorded_attributes = frozenset({"last_read", "last_write", "reading_entry_id", "reading_section"})
    _read_generation = 0
    _session_active: bool | None = None

    async def async_added_to_hass(self) -> None:
        """Track the connection whose model handshake has completed."""
        await super().async_added_to_hass()
        self._session_active = self._client.connected
        self._client.add_connection_callback(self._on_connection_change)

    def _on_connection_change(self, connected: bool) -> None:
        self._session_active = connected
        self._read_generation += 1

    @property
    def _reading(self) -> dict:
        history = entry_history(self.hass, self._entry)
        return history.settings.get(self.unique_id, {}) if history is not None else {}

    @property
    def extra_state_attributes(self) -> dict:
        """Publish the times of measured and acknowledged values."""
        reading = self._reading
        if not reading:
            return {}
        return {**self._reading_source("settings"),
                **{key: value for key, value in reading.items() if key != "value"}}

    def _remember(self, value: int | float | str, *, written: bool = False, observed_at: str | None = None) -> None:
        history = entry_history(self.hass, self._entry)
        if history is not None:
            desc = getattr(self, "_desc", None)
            caps = self._client.capabilities
            history.remember_setting(
                self.unique_id, value, written=written, observed_at=observed_at,
                descriptor=desc if caps and desc in caps.settings else None,
            )

    async def _read_setting(self, reader: Callable[[int], Awaitable[int | None]], register: int) -> int | None:
        if not self._client.connected or not self._supported():
            return None
        generation = self._read_generation
        value = await reader(register)
        if value is None or generation != self._read_generation or not self._client.connected:
            return None
        self._remember(value)
        return value

    async def _write_setting(
        self, writer: Callable[[int, _SettingValue], Awaitable[bool]], register: int, value: _SettingValue,
    ) -> bool:
        self._require_write()
        generation = self._read_generation
        if not await writer(register, value):
            return False
        if generation != self._read_generation or not self._client.connected:
            return False
        self._remember(value, written=True)
        return True

    def _supported(self) -> bool:
        caps = self._client.capabilities
        desc = getattr(self, "_desc", None)
        if desc is not None and desc.setting_id >= 100 and caps is not None and desc not in caps.settings:
            return False
        setting_id = getattr(self, "_setting_id", None)
        return setting_id is None or self._client.brand.can_read_setting(caps, setting_id)

    @property
    def available(self) -> bool:
        """Display a supported live setting or a previously confirmed offline value."""
        if self._client.connected:
            return bool(self._supported())
        return bool(self._reading) and (self._client.capabilities is None or self._supported())

    def _require_write(self) -> None:
        if self._session_active is False or not self._client.connected or not self._supported():
            raise ServiceValidationError("This setting requires a connected, supported coffee machine")


@dataclass
class LocalControlData(ExtraStoredData):
    """Keep the underlying choice even when the entity is unavailable."""

    value: str | int | float | None

    def as_dict(self) -> dict[str, str | int | float | None]:
        return {"value": self.value}


class MelittaLocalControl(MelittaDeviceMixin, RestoreEntity):
    """Restore local choices; machine-owned settings keep their live reads."""

    _client_attr: str
    _attr_should_poll = False

    @property
    def extra_restore_state_data(self) -> LocalControlData:
        return LocalControlData(getattr(self._client, self._client_attr))

    async def async_get_last_control_value(
        self, legacy_attribute: str | None = None,
    ) -> object:
        """Read native data, falling back to state recorded before this feature."""
        if (extra := await self.async_get_last_extra_data()) is not None:
            data = extra.as_dict()
            if "value" in data:
                return data["value"]
        last = await self.async_get_last_state()
        if last is None or last.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            return None
        return last.attributes.get(legacy_attribute) if legacy_attribute else last.state
