"""Last confirmed readings for one configured coffee machine."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .coffee_platform.contract import CoffeeMachineClient
from .coffee_platform.domain import SettingDescriptor, StatDescriptor
from .const import DOMAIN

STAT_HISTORY_KEY = f"{DOMAIN}_stat_history"


def statistics_store(hass: HomeAssistant, entry_id: str) -> Store[dict]:
    """Return the versioned Home Assistant store for this entry's machine readings."""
    return Store(hass, 1, f"{DOMAIN}.statistics.{entry_id}", atomic_writes=True)


def entry_history(hass: HomeAssistant | None, entry: ConfigEntry) -> StatisticHistory | None:
    """Look up the shared display cache for a loaded config entry."""
    return hass.data.get(STAT_HISTORY_KEY, {}).get(entry.entry_id) if hass is not None else None


class StatisticHistory:
    """Persist measured data independently of BLE availability and entity names."""

    def __init__(self, hass: HomeAssistant, entry_id: str, brand: str) -> None:
        self.store = statistics_store(hass, entry_id)
        self.brand = brand
        self.family: str | None = None
        self.stats: dict[StatDescriptor, tuple[int, str]] = {}
        self.total: int | None = None
        self.total_read: str | None = None
        self.counters: dict[str, int] = {}
        self.settings: dict[str, dict] = {}
        self.descriptors: dict[str, SettingDescriptor] = {}
        self.slots: dict[str, dict[str, dict]] = {}
        self.slot_names: dict[str, str] = {}
        self.identity: dict[str, dict] = {}
        self._dirty = False

    async def load(self) -> None:
        """Load readings made by the same configured brand."""
        data = await self.store.async_load()
        if not data or data.get("brand") != self.brand:
            return
        self.family = data.get("family")
        for desc, value, stamp in data.get("stats", []):
            self.stats[StatDescriptor(**desc)] = (value, stamp)
        self.total = data.get("total")
        self.total_read = data.get("total_read")
        self.counters = data.get("counters", {})
        self.settings = data.get("settings", {})
        for key, fields in data.get("descriptors", {}).items():
            self.descriptors[key] = SettingDescriptor(
                **{**fields, "options": tuple(tuple(option) for option in fields["options"])}
            )
        self.slots = data.get("slots", {})
        self.slot_names = data.get("slot_names", {})
        self.identity = data.get("identity", {})

    def _snapshot(self) -> dict[str, Any]:
        return {
            "brand": self.brand, "family": self.family,
            "stats": [(asdict(d), value, stamp) for d, (value, stamp) in self.stats.items()],
            "total": self.total, "total_read": self.total_read, "counters": dict(self.counters),
            "settings": self.settings, "slots": self.slots, "slot_names": self.slot_names,
            "descriptors": {k: asdict(d) for k, d in self.descriptors.items()},
            "identity": self.identity,
        }

    def _changed(self) -> None:
        self._dirty = True
        self.store.async_delay_save(self._snapshot, 5)

    def select_profile(self, family: str, descriptors: tuple[StatDescriptor, ...]) -> None:
        """Discard data whose register no longer describes the same statistic."""
        if family != self.family:
            self.stats.clear()
            self.counters.clear()
            self.total = None
            self.total_read = None
            self.settings.clear()
            self.descriptors.clear()
            self.slots.clear()
            self.slot_names.clear()
            self.identity.clear()
        # A label correction can explicitly preserve the original entity key.
        # Keep the timestamp only for the same register and decoding rules.
        previous = {d.entity_key or d.key: d for d in self.stats}
        retained = {}
        for descriptor in descriptors:
            old = previous.get(descriptor.entity_key or descriptor.key)
            if old == descriptor or (
                old and descriptor.entity_key and old.stat_id == descriptor.stat_id
                and old.value_mask == descriptor.value_mask and old.unit == descriptor.unit
                and old.is_diagnostic == descriptor.is_diagnostic
            ):
                retained[descriptor] = self.stats[old]
        if family != self.family or retained != self.stats:
            self.family = family
            self.stats = retained
            self._changed()

    def record(self, descriptor: StatDescriptor, value: int) -> None:
        """Record one successful register read, including zero and counter resets."""
        self.stats[descriptor] = (value, dt_util.utcnow().isoformat())
        self._changed()

    def record_cups(self, total: int | None, counters: dict[str, int]) -> None:
        """Merge successful recipe reads and timestamp only a successful total."""
        if total is None and not counters:
            return
        if total is not None:
            self.total = total
            self.total_read = dt_util.utcnow().isoformat()
        self.counters.update(counters)
        self._changed()

    def remember_setting(
        self, key: str, value: int | float | str, *, written: bool = False,
        descriptor: SettingDescriptor | None = None, observed_at: str | None = None,
    ) -> None:
        """Remember a measured or acknowledged setting and distinguish its source."""
        reading = self.settings.setdefault(key, {})
        reading["value"] = value
        reading["last_write" if written else "last_read"] = observed_at or dt_util.utcnow().isoformat()
        if descriptor is not None:
            self.descriptors[key] = descriptor
        self._changed()

    def record_identity(self, client: CoffeeMachineClient) -> None:
        """Remember each identity field supplied by the completed handshake."""
        stamp = dt_util.utcnow().isoformat()
        for key, value in (("firmware", client.firmware_version), ("serial", client.serial_number),
                           ("features", client.features)):
            if isinstance(value, (str, int)):
                self.identity[key] = {"value": value, "last_read": stamp}
                self._changed()

    def bind_model(self, client: CoffeeMachineClient) -> None:
        """Invalidate incompatible cached fields before any platform handles reconnect."""
        caps = client.capabilities
        if caps is None:
            return
        self.select_profile(caps.family_key, caps.stats)
        for key, desc in tuple(self.descriptors.items()):
            if desc not in caps.settings:
                del self.descriptors[key]
                self.settings.pop(key, None)
                self._changed()
        layout = client.brand.mycoffee_layout(caps.family_key)
        if caps.mycoffee_named_slot_flag is None and self.slot_names:
            self.slot_names.clear()
            self._changed()
        for slot, fields in tuple(self.slots.items()):
            for param, reading in tuple(fields.items()):
                offset = getattr(layout, f"{param}_offset", None)
                if (int(slot) >= caps.my_coffee_slots or offset is None
                        or reading.get("offset", offset) != offset):
                    del fields[param]
                    self._changed()
            if not fields:
                del self.slots[slot]
                self.slot_names.pop(slot, None)

    def record_slots(self, client: CoffeeMachineClient) -> None:
        """Merge measured MyCoffee fields without supplying cached data to brew actions."""
        caps = client.capabilities
        slots = client.my_coffee_slots
        if caps is None or not isinstance(slots, list):
            return
        layout = client.brand.mycoffee_layout(caps.family_key)
        if layout is None:
            return
        for index, fields in enumerate(slots[:caps.my_coffee_slots]):
            key = str(index)
            for param, raw in fields.items():
                offset = getattr(layout, f"{param}_offset", None)
                if offset is None:
                    continue
                stamp = client.my_coffee_read_at.get((index, param))
                if not isinstance(stamp, str):
                    continue
                unit = caps.recipe_amount_unit if param.endswith("_amount") else None
                value = raw / 10 if unit and layout.fluid_write_scale_10 else raw
                self.slots.setdefault(key, {})[param] = {
                    "raw_value": raw, "value": value, "unit": unit, "last_read": stamp, "offset": offset,
                }
                self._changed()
            if "enabled" in fields and fields["enabled"] != caps.mycoffee_named_slot_flag:
                self.slot_names.pop(key, None)
            elif isinstance(name := client.my_coffee_names.get(index), str) and name:
                self.slot_names[key] = name
                self._changed()

    async def flush(self) -> None:
        """Finish a pending save before the config entry can be reloaded."""
        if self._dirty:
            await self.store.async_save(self._snapshot())
            self._dirty = False
