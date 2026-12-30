"""Sensor platform — state, activity, progress, cup counters, diagnostics."""

from __future__ import annotations

import logging

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_NAME, PERCENTAGE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from ._brand_stats import BrandStatsCoordinator
from ._stat_history import StatisticHistory, entry_history
from .ble_client import resolve_caps_from_scanner
from .const import CONF_FAMILY_OVERRIDE
from .coffee_platform.contract import CoffeeMachineClient
from .coffee_platform.domain import MachineCapabilities, StatDescriptor
from .const import FeatureFlags, InfoMessage, MachineProcess, Manipulation, SubProcess
from .entity import MelittaDeviceMixin
from .protocol import MachineStatus
from .status_editor import StatusEditor, display_status
from .ui_contract import build_bridge_attributes, build_status_tokens


PARALLEL_UPDATES = 0  # BLE: single connection, serialize via locks

_LOGGER = logging.getLogger("melitta_barista")


PROCESS_LABELS: dict[MachineProcess, str] = {
    MachineProcess.READY: "Ready",
    MachineProcess.PRODUCT: "Brewing",
    MachineProcess.CLEANING: "Cleaning",
    MachineProcess.DESCALING: "Descaling",
    MachineProcess.FILTER_INSERT: "Filter Insert",
    MachineProcess.FILTER_REPLACE: "Filter Replace",
    MachineProcess.FILTER_REMOVE: "Filter Remove",
    MachineProcess.SWITCH_OFF: "Off",
    MachineProcess.EASY_CLEAN: "Easy Clean",
    MachineProcess.INTENSIVE_CLEAN: "Intensive Clean",
    MachineProcess.EVAPORATING: "Evaporating",
    MachineProcess.BUSY: "Busy",
}

SUBPROCESS_LABELS: dict[SubProcess, str] = {
    SubProcess.GRINDING: "Grinding",
    SubProcess.COFFEE: "Extracting",
    SubProcess.STEAM: "Steaming",
    SubProcess.WATER: "Dispensing Water",
    SubProcess.PREPARE: "Preparing",
}

MANIPULATION_LABELS: dict[Manipulation, str] = {
    Manipulation.NONE: "None",
    Manipulation.BU_REMOVED: "Brew Unit Removed",
    Manipulation.TRAYS_MISSING: "Trays Missing",
    Manipulation.EMPTY_TRAYS: "Empty Trays",
    Manipulation.FILL_WATER: "Fill Water",
    Manipulation.CLOSE_POWDER_LID: "Close Powder Lid",
    Manipulation.FILL_POWDER: "Fill Powder",
    Manipulation.MOVE_CUP_TO_FROTHER: "Move Cup to Frother",
    Manipulation.FLUSH_REQUIRED: "Flush Required",
    Manipulation.EASY_CLEAN_CONFIRM: "Easy Clean Confirmation",
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up sensor entities for the configured coffee machine."""
    client: CoffeeMachineClient = entry.runtime_data
    name = entry.data.get(CONF_NAME) or f"{client.brand.brand_name} Coffee Machine"

    entities = [
        MelittaStateSensor(client, entry, name),
        MelittaActivitySensor(client, entry, name),
        MelittaProgressSensor(client, entry, name),
        MelittaActionRequiredSensor(client, entry, name),
        MelittaConnectionSensor(client, entry, name),
        MelittaFirmwareSensor(client, entry, name),
        MelittaSerialSensor(client, entry, name),
        MelittaFeaturesSensor(client, entry, name),
    ]

    # Legacy MelittaTotalCupsSensor reads HR id=150 (TOTAL_CUPS_ID) which
    # is a Melitta-specific register. On Nivona the register doesn't
    # exist and the sensor stayed at `unknown` (reported in #15). For
    # non-Melitta brands the equivalent counter is exposed via the
    # capability-driven `BrandStatSensor` (`total_beverages`, id 213 on
    # 8000 family, id 215 on 1030, etc.) — no need to register the
    # Melitta-specific sensor at all.
    # Capabilities may be None at setup time (resolved after BLE connect).
    # For brands that don't use the legacy total-cups sensor, fall back
    # to early family detection via the BLE scanner cache so generic
    # capability-driven stat sensors can register without waiting.
    caps = client.capabilities
    if caps is None:
        caps = resolve_caps_from_scanner(
            hass, entry.data.get(CONF_ADDRESS, ""), client.brand,
            entry.options.get(CONF_FAMILY_OVERRIDE),
        )

    history = entry_history(hass, entry) or StatisticHistory(hass, entry.entry_id, client.brand.brand_slug)
    if (client.capabilities is None and history and history.family and caps
            and caps.family_key != history.family):
        caps = None
    family_hint = caps.family_key if caps else entry.options.get(CONF_FAMILY_OVERRIDE)
    if history.family and family_hint and history.family != family_hint:
        history.select_profile(family_hint, ())
    stats_coordinator: BrandStatsCoordinator | None = None
    stat_entities: dict[str, BrandStatSensor] = {}
    added_capability_ids: set[str] = set()

    @callback
    def remember_cups() -> None:
        resolved = client.capabilities
        if resolved is not None and resolved.uses_legacy_total_cups_sensor:
            history.record_cups(client.total_cups, client.cup_counters)

    client.add_cups_callback(remember_cups)
    entry.async_on_unload(lambda: client.remove_cups_callback(remember_cups))

    @callback
    def remember_slots() -> None:
        if client.connected:
            history.record_slots(client)

    client.add_mycoffee_callback(remember_slots)
    entry.async_on_unload(lambda: client.remove_mycoffee_callback(remember_slots))

    def statistic_entities(descriptors: tuple[StatDescriptor, ...]) -> list:
        nonlocal stats_coordinator
        if stats_coordinator is None:
            stats_coordinator = BrandStatsCoordinator(hass, client, history)
            entry.async_on_unload(stats_coordinator.close)
        # Offline descriptors create entities. Only live capabilities authorize reads.
        live = client.capabilities
        stats_coordinator.set_descriptors(live.stats if live is not None else ())
        built = []
        for descriptor in descriptors:
            key = descriptor.entity_key or descriptor.key
            if key in stat_entities:
                stat_entities[key].set_descriptor(descriptor)
            else:
                sensor = BrandStatSensor(client, entry, name, descriptor, stats_coordinator)
                stat_entities[key] = sensor
                built.append(sensor)
        return built

    def capability_entities(resolved: MachineCapabilities) -> list:
        """The sensors that only exist once the machine's family is known."""
        built: list = []
        if client.capabilities is not None:
            history.select_profile(resolved.family_key, resolved.stats)

        # Legacy Melitta total-cups sensor reads HR id 150 — capability-flagged
        # because the register doesn't exist on other brands and would surface
        # as "unknown".
        if resolved.uses_legacy_total_cups_sensor:
            built.append(MelittaTotalCupsSensor(client, entry, name, history))

        # Generic capability-driven stat sensors — only for brands that
        # expose a stats table AND don't already have a hand-tailored
        # total-cups sensor (Melitta).
        elif resolved.stats:
            built.extend(statistic_entities(resolved.stats))

        # MyCoffee slot amount sensors — Nivona only. For each slot 0..N-1,
        # register one sensor per amount param (coffee / water / milk /
        # milk_foam) that the family's MyCoffee layout actually exposes
        # (the 600 family for example has no ``milk_amount_offset``). The
        # cache is populated by the post-connect bulk read in
        # ``BleRecipesMixin.read_mycoffee_slots``; sensors stay
        # ``unavailable`` until the first read completes. Melitta's
        # ``mycoffee_layout`` returns None and the block short-circuits.
        layout = client.brand.mycoffee_layout(resolved.family_key)
        if layout is not None and resolved.my_coffee_slots > 0:
            from ._ble_recipes import _MYCOFFEE_AMOUNT_PARAMS  # noqa: PLC0415
            for slot in range(resolved.my_coffee_slots):
                for param_key in _MYCOFFEE_AMOUNT_PARAMS:
                    if getattr(layout, f"{param_key}_offset") is None:
                        continue
                    built.append(
                        NivonaMyCoffeeAmountSensor(
                            client, entry, name, slot, param_key,
                        )
                    )
        missing = [e for e in built if e.unique_id not in added_capability_ids]
        added_capability_ids.update(e.unique_id for e in missing)
        return missing

    @callback
    def on_connected(connected: bool) -> None:
        # Register missing entities even if an earlier family-level lookup
        # succeeded: HL can later refine four MyCoffee slots into five.
        if connected and client.capabilities is not None:
            async_add_entities(capability_entities(client.capabilities))

    client.add_connection_callback(on_connected)
    entry.async_on_unload(lambda: client.remove_connection_callback(on_connected))

    if caps is not None:
        entities.extend(capability_entities(caps))

    # A powered-off machine may have no scanner entry at HA startup.
    # Register only statistics actually observed on this config entry.
    if client.capabilities is None and (not family_hint or family_hint == history.family):
        if history.stats:
            known = {d.entity_key or d.key: d for d in (caps.stats if caps else ())}
            known.update({d.entity_key or d.key: d for d in history.stats})
            entities.extend(statistic_entities(tuple(known.values())))
        if history.total is not None:
            cups = MelittaTotalCupsSensor(client, entry, name, history)
            if cups.unique_id not in added_capability_ids:
                entities.append(cups)
                added_capability_ids.add(cups.unique_id)
        for slot, fields in history.slots.items():
            for key in fields:
                field = NivonaMyCoffeeAmountSensor(client, entry, name, int(slot), key)
                if field.unique_id not in added_capability_ids:
                    entities.append(field)
                    added_capability_ids.add(field.unique_id)

    async_add_entities(entities)


class _MelittaSensorBase(MelittaDeviceMixin, SensorEntity):
    """Base class shared by all sensor entities."""

    _attr_has_entity_name = True

    def __init__(self, client: CoffeeMachineClient, entry: ConfigEntry, name: str) -> None:
        self._client = client
        self._entry = entry
        self._machine_name = name

    async def async_added_to_hass(self) -> None:
        """Subscribe to machine and display profile changes."""
        self._client.add_status_callback(self._on_status_update)
        self._client.add_connection_callback(self._on_connection_change)
        editor = getattr(self._client, "status_editor", None)
        if isinstance(editor, StatusEditor):
            editor.listeners.add(self.async_write_ha_state)

    async def async_will_remove_from_hass(self) -> None:
        """Remove machine and display profile subscriptions."""
        self._client.remove_status_callback(self._on_status_update)
        self._client.remove_connection_callback(self._on_connection_change)
        editor = getattr(self._client, "status_editor", None)
        if isinstance(editor, StatusEditor):
            editor.listeners.discard(self.async_write_ha_state)

    @callback
    def _on_status_update(self, status: MachineStatus) -> None:
        self.async_write_ha_state()

    @callback
    def _on_connection_change(self, connected: bool) -> None:
        self.async_write_ha_state()


class MelittaStateSensor(_MelittaSensorBase):
    """Machine state (Ready, Brewing, Cleaning, etc.)."""

    _attr_name = "State"
    _attr_icon = "mdi:coffee-maker"

    async def async_added_to_hass(self) -> None:
        """Refresh when confirmation ends without a new machine status."""
        await super().async_added_to_hass()
        listeners = getattr(self._client, "confirmation_listeners", None)
        if listeners is not None:
            listeners.add(self.async_write_ha_state)

    async def async_will_remove_from_hass(self) -> None:
        """Detach the display-only listener before removing this entity."""
        listeners = getattr(self._client, "confirmation_listeners", None)
        if listeners is not None:
            listeners.discard(self.async_write_ha_state)
        await super().async_will_remove_from_hass()

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_state"

    @property
    def available(self) -> bool:
        return self._client.connected and self._client.status is not None

    @property
    def native_value(self) -> str | None:
        """Return the process name for the connected machine."""
        status = display_status(self._client)
        if status is None or status.process is None:
            return None
        return status.maintenance_label or PROCESS_LABELS.get(status.process, status.process.name)

    @property
    def extra_state_attributes(self) -> dict:
        """Legacy attrs plus the UI Contract v1 live token block (§3.4 B).

        `process_id` and `info_messages` keep their exact legacy content
        (`info_messages` is hereby a frozen token list — no alias key).
        The additive `*_token` / `is_brewing` / `awaiting_confirmation`
        keys come from `ui_contract.build_status_tokens`; the entity's
        availability gate and `native_value` stay frozen (spec §5.2.3),
        so HA strips these attributes exactly when it did before.
        """
        status = display_status(self._client)
        attrs: dict = {}
        if status is not None:
            if status.process is not None:
                attrs["process_id"] = status.process.value
            if status.message_key == "fill_beans":
                attrs["bean_notice"] = "FILL_BEANS"
            if status.info_messages:
                flags = [m.name for m in InfoMessage if status.info_messages & m]
                if flags:
                    attrs["info_messages"] = flags
                    attrs["maintenance_entry_id"] = self._entry.entry_id
                    if status.info_messages & InfoMessage.EASY_CLEAN:
                        attrs["care_action_due"] = "easy_clean"
        tokens = build_status_tokens(status, self._client.connected)
        if status is not self._client.status:
            # Keep control signals aligned with the actual machine, even for custom labels.
            native = build_status_tokens(self._client.status, self._client.connected)
            for key in ("is_brewing", "awaiting_confirmation"):
                tokens[key] = native[key]
        attrs.update(tokens)
        attrs["auto_confirming"] = (
            getattr(self._client, "easy_clean_auto_confirming", False) is True
        )
        return attrs


class MelittaActivitySensor(_MelittaSensorBase):
    """Current preparation phase or verified maintenance activity."""

    _attr_name = "Activity"
    _attr_icon = "mdi:coffee"

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_activity"

    @property
    def available(self) -> bool:
        return self._client.connected

    @property
    def native_value(self) -> str | None:
        """Show the current activity using decoded phase or maintenance status."""
        status = display_status(self._client)
        if status is None:
            return "Idle"
        if status.maintenance_label:
            return status.maintenance_label
        if status.sub_process is not None:
            return SUBPROCESS_LABELS.get(status.sub_process, status.sub_process.name)
        if status.process is not None and (
            status.report_process_activity or status.maintenance_raw_progress_max is not None
        ):
            return PROCESS_LABELS.get(status.process, status.process.name)
        return "Idle"


class MelittaProgressSensor(_MelittaSensorBase):
    """Progress percentage during brewing/cleaning."""

    _attr_name = "Progress"
    _attr_icon = "mdi:progress-clock"
    _attr_native_unit_of_measurement = PERCENTAGE

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_progress"

    @property
    def available(self) -> bool:
        """The current process can only be observed on a live connection."""
        return self._client.connected

    @property
    def native_value(self) -> int | None:
        status = display_status(self._client)
        if status is None:
            return None
        if status.process in (MachineProcess.READY, None):
            return None
        return status.progress


class MelittaActionRequiredSensor(_MelittaSensorBase):
    """Required user action (Fill Water, Empty Trays, etc.)."""

    _attr_name = "Action Required"
    _attr_icon = "mdi:alert-circle"

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_manipulation"

    @property
    def available(self) -> bool:
        """The current process can only be observed on a live connection."""
        return self._client.connected

    @property
    def native_value(self) -> str | None:
        status = display_status(self._client)
        if status is None:
            return None
        if status.manipulation == Manipulation.NONE and (notices := status.bean_notices):
            if len(notices) == 2:
                return "Fill Bean Hoppers 1 and 2"
            return {
                "FILL_BEANS": "Fill Beans",
                "FILL_BEANS_1": "Fill Bean Hopper 1",
                "FILL_BEANS_2": "Fill Bean Hopper 2",
            }[notices[0]]
        return MANIPULATION_LABELS.get(status.manipulation, "None")

    @property
    def icon(self) -> str:
        status = display_status(self._client)
        if status and (status.manipulation != Manipulation.NONE or status.bean_notices):
            return "mdi:alert-circle"
        return "mdi:check-circle"


class MelittaConnectionSensor(_MelittaSensorBase):
    """BLE connection state + UI Contract v1 bridge attributes.

    Deliberately has NO ``available`` override (spec §2.1): the sensor is
    always available, so the bridge block below never flickers with
    machine state and clients can detect token mode at any time.
    """

    _attr_name = "Connection"
    _attr_icon = "mdi:bluetooth-connect"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_connection"

    @property
    def native_value(self) -> str:
        return "Connected" if self._client.connected else "Disconnected"

    @property
    def extra_state_attributes(self) -> dict:
        """Always-present UI Contract bridge block (spec §3.4 block A).

        `entry_id`, `contract_version` and `connected` are always
        emitted; `contract_fingerprint` is omitted only pre-handshake
        (no MachineCapabilities yet — matching `contract_not_ready`).
        """
        return build_bridge_attributes(self._entry, self._client)

    @property
    def icon(self) -> str:
        return "mdi:bluetooth-connect" if self._client.connected else "mdi:bluetooth-off"


class _IdentitySensor(_MelittaSensorBase):
    """Expose the most recent measured identity field across HA restarts."""

    _identity_key: str
    _unrecorded_attributes = frozenset({"last_read", "reading_entry_id", "reading_section"})

    @property
    def _saved(self) -> dict:
        history = entry_history(self.hass, self._entry)
        return history.identity.get(self._identity_key, {}) if history else {}

    @property
    def extra_state_attributes(self) -> dict:
        reading = self._saved
        return {**self._reading_source("identity"), "last_read": reading["last_read"]} if reading else {}


class MelittaFirmwareSensor(_IdentitySensor):
    """Firmware version."""

    _identity_key = "firmware"
    _attr_name = "Firmware"
    _attr_icon = "mdi:chip"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_firmware"

    @property
    def native_value(self) -> str | None:
        return self._client.firmware_version or self._saved.get("value")


class MelittaSerialSensor(_IdentitySensor):
    """Machine serial number (read via HL on connect)."""

    _identity_key = "serial"
    _attr_translation_key = "serial_number"
    _attr_icon = "mdi:identifier"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_serial"

    @property
    def native_value(self) -> str | None:
        return self._client.serial_number or self._saved.get("value")


class MelittaFeaturesSensor(_IdentitySensor):
    """Machine capability flags (HI). Disabled by default."""

    _identity_key = "features"
    _attr_name = "Features"
    _attr_icon = "mdi:feature-search-outline"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_features"

    @property
    def native_value(self) -> str | None:
        f = self._client.features
        if f is None and (saved := self._saved.get("value")) is not None:
            f = FeatureFlags(saved)
        if f is None:
            return None
        names = [flag.name for flag in FeatureFlags if flag in f and flag.name]
        return ", ".join(names) if names else "none"

    @property
    def extra_state_attributes(self) -> dict:
        f = self._client.features
        if f is None and (saved := self._saved.get("value")) is not None:
            f = FeatureFlags(saved)
        if f is None:
            return {}
        return {**super().extra_state_attributes, "raw": f"0x{int(f):02x}"}


class MelittaTotalCupsSensor(_MelittaSensorBase):
    """Last measured total cups and successful per-recipe readings."""

    _attr_name = "Total Cups"
    _attr_icon = "mdi:coffee"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = "cups"
    _unrecorded_attributes = frozenset({"last_read", "reading_entry_id", "reading_section"})

    def __init__(
        self, client: CoffeeMachineClient, entry: ConfigEntry, name: str, history: StatisticHistory,
    ) -> None:
        super().__init__(client, entry, name)
        self._history = history

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_total_cups"

    async def async_added_to_hass(self) -> None:
        """Subscribe to the results of the existing counter refresh."""
        await super().async_added_to_hass()
        self._client.add_cups_callback(self.async_write_ha_state)
        self.async_on_remove(lambda: self._client.remove_cups_callback(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        """Expose a measured total while its model remains eligible."""
        caps = self._client.capabilities
        return self.native_value is not None and (caps is None or caps.uses_legacy_total_cups_sensor)

    @property
    def native_value(self) -> int | None:
        """Return the last successful total, including zero."""
        return self._history.total

    @property
    def extra_state_attributes(self) -> dict:
        """Supply the retained recipe counts and timestamp of the total."""
        attrs = {name: count for name, count in self._history.counters.items() if count > 0}
        if self._history.total_read is not None:
            attrs.update(self._reading_source("cups"))
            attrs["last_read"] = self._history.total_read
        return attrs


# ---------------------------------------------------------------------------
# Brand capability-driven generic stat sensor
# ---------------------------------------------------------------------------

class BrandStatSensor(_MelittaSensorBase):
    """Capability-driven statistic using the entry's shared read cache."""

    _unrecorded_attributes = frozenset({"last_read", "reading_entry_id", "reading_section"})

    def __init__(
        self, client: CoffeeMachineClient, entry: ConfigEntry, name: str,
        descriptor: StatDescriptor, coordinator: BrandStatsCoordinator,
    ) -> None:
        super().__init__(client, entry, name)
        self._coordinator = coordinator
        self.set_descriptor(descriptor)

    def set_descriptor(self, descriptor: StatDescriptor) -> None:
        """Use the current model's register and decoding for this entity ID."""
        self._desc = descriptor
        self._attr_name = descriptor.title
        self._attr_translation_key = descriptor.key
        self._attr_entity_category = EntityCategory.DIAGNOSTIC if descriptor.is_diagnostic else None
        self._attr_state_class = None
        if descriptor.unit == "%":
            self._attr_native_unit_of_measurement = PERCENTAGE
        elif descriptor.unit == "count":
            self._attr_native_unit_of_measurement = None
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
        elif descriptor.unit is None:
            # Warning flag or raw usage gauge with no known physical unit.
            self._attr_native_unit_of_measurement = None

    @property
    def unique_id(self) -> str:
        """Keep the identity of the physical register across label corrections."""
        return f"{self._client.address}_stat_{self._desc.entity_key or self._desc.key}"

    @property
    def native_value(self) -> int | None:
        """Decode only the count bits declared by the brand's descriptor."""
        history = self._coordinator.history
        if history is None:
            value = self._coordinator.values.get(self._desc.stat_id)
        elif reading := history.stats.get(self._desc):
            value = reading[0]
        else:
            return None
        if value is not None and self._desc.value_mask is not None:
            return value & self._desc.value_mask
        return value

    @property
    def available(self) -> bool:
        """Expose a supported live sensor or its last confirmed offline reading."""
        caps = self._client.capabilities
        if caps is not None and self._desc not in caps.stats:
            return False
        return (self._client.connected and caps is not None) or self.native_value is not None

    @property
    def extra_state_attributes(self) -> dict:
        """Report when the machine last returned this register successfully."""
        history = self._coordinator.history
        reading = history.stats.get(self._desc) if history is not None else None
        if reading is None:
            return {}
        section = "stats" if self._desc.unit == "count" else "care"
        attrs = {**self._reading_source(section), "last_read": reading[1], "reading_key": self._desc.key}
        if self._desc.key == "descale_warning" and self.native_value == 1:
            attrs["care_action_due"] = "descaling"
        return attrs

    @property
    def icon(self) -> str:
        unit = self._desc.unit
        if unit == "%":
            return "mdi:percent"
        if unit == "count":
            return "mdi:counter"
        return "mdi:alert-circle-outline"   # flag

    async def async_added_to_hass(self) -> None:
        """Subscribe to cached updates and join the initial shared refresh."""
        await super().async_added_to_hass()
        self.async_on_remove(self._coordinator.subscribe(self.async_write_ha_state))
        self._coordinator.request_initial_refresh()


class NivonaMyCoffeeAmountSensor(_MelittaSensorBase):
    """Read-only MyCoffee fluid amounts, flags and levels for Nivona.

    Reads from the client's ``my_coffee_slots`` cache, which is filled
    once per connect by ``BleRecipesMixin.read_mycoffee_slots``. Stays
    ``unavailable`` until that first read completes.

    Exposes fluid amounts, strength, temperature and the enabled flag
    when the family's MyCoffee layout defines their register offsets.
    Only fluid amounts receive quantity units and scaling.
    """

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = None  # fallback for unresolved quantity units

    # Human-readable suffix per param + an icon hint.
    _LABELS = {
        "coffee_amount": "coffee amount",
        "water_amount": "water amount",
        "milk_amount": "milk amount",
        "milk_foam_amount": "milk foam amount",
        "enabled": "enabled",
        "strength": "strength",
        "temperature": "temperature",
    }

    _ICONS = {
        "coffee_amount": "mdi:cup-outline",
        "water_amount": "mdi:cup-water",
        "milk_amount": "mdi:bottle-tonic-plus-outline",
        "milk_foam_amount": "mdi:bottle-tonic-outline",
        "enabled": "mdi:check-circle-outline",
        "strength": "mdi:weight",
        "temperature": "mdi:thermometer",
    }

    def __init__(
        self,
        client: CoffeeMachineClient,
        entry: ConfigEntry,
        name: str,
        slot: int,
        param_key: str,
    ) -> None:
        super().__init__(client, entry, name)
        self._slot = slot
        self._param_key = param_key
        label = self._LABELS.get(param_key, param_key.replace("_", " "))
        self._attr_name = f"MyCoffee slot {slot + 1} {label}"
        self._attr_translation_key = f"mycoffee_{param_key}"
        self._attr_translation_placeholders = {"slot": str(slot + 1)}
        self._attr_icon = self._ICONS.get(param_key, "mdi:cup-outline")

    @property
    def unique_id(self) -> str:
        return (
            f"{self._client.address}_mycoffee_slot_{self._slot}_{self._param_key}"
        )

    _unrecorded_attributes = frozenset({"last_read", "reading_entry_id", "reading_section"})

    @property
    def _saved(self) -> dict:
        history = entry_history(self.hass, self._entry)
        return history.slots.get(str(self._slot), {}).get(self._param_key, {}) if history else {}

    @property
    def _live_raw(self) -> int | None:
        slots = self._client.my_coffee_slots
        if self._client.connected and slots is not None and self._slot < len(slots):
            return slots[self._slot].get(self._param_key)
        return None

    @property
    def available(self) -> bool:
        """Show observed fields that are compatible with the current slot layout."""
        caps = self._client.capabilities
        if caps is not None:
            layout = self._client.brand.mycoffee_layout(caps.family_key)
            if self._slot >= caps.my_coffee_slots or getattr(layout, f"{self._param_key}_offset", None) is None:
                return False
        return self._live_raw is not None or bool(self._saved)

    @property
    def native_value(self) -> int | float | None:
        """Preserve native quantities across disconnects and partial slot reads."""
        raw = self._live_raw
        if raw is None:
            return self._saved.get("value")
        caps = self._client.capabilities
        if caps is not None and self.native_unit_of_measurement is not None:
            layout = self._client.brand.mycoffee_layout(caps.family_key)
            if layout is not None and layout.fluid_write_scale_10:
                return raw / 10
        return raw

    @property
    def native_unit_of_measurement(self) -> str | None:
        """Only fluid amount fields have physical units."""
        if not self._param_key.endswith("_amount"):
            return None
        caps = self._client.capabilities
        return caps.recipe_amount_unit if caps is not None else self._saved.get("unit")

    @property
    def extra_state_attributes(self) -> dict:
        """Report raw units, observation time and an observed owner-programmed label."""
        saved = self._saved
        raw = self._live_raw
        attrs = {"raw_value": raw if raw is not None else saved.get("raw_value")}
        if saved:
            attrs.update(self._reading_source("mycoffee"))
            attrs["mycoffee_slot"] = self._slot
            attrs["reading_key"] = self._param_key
            caps = self._client.capabilities
            if caps and self._param_key == "enabled":
                attrs["mycoffee_enabled"] = attrs["raw_value"] in caps.mycoffee_enabled_values
            attrs["last_read"] = saved["last_read"]
            history = entry_history(self.hass, self._entry)
            if name := history.slot_names.get(str(self._slot)):
                attrs["recipe_name"] = name
        return attrs

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._client.add_mycoffee_callback(self._on_mycoffee_update)

    async def async_will_remove_from_hass(self) -> None:
        await super().async_will_remove_from_hass()
        self._client.remove_mycoffee_callback(self._on_mycoffee_update)

    @callback
    def _on_mycoffee_update(self) -> None:
        self.async_write_ha_state()
