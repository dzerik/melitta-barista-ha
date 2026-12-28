"""Select platform — recipes, profiles, freestyle options, per-brand settings."""

from __future__ import annotations

import asyncio
import logging

from bleak.exc import BleakError

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers import entity_registry as er
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.helpers.restore_state import RestoreEntity

from ._stat_history import entry_history
from .ble_client import resolve_caps_from_scanner
from .const import CONF_FAMILY_OVERRIDE
from .coffee_platform.contract import CoffeeMachineClient
from .coffee_platform.domain import MachineCapabilities, SettingDescriptor
from .const import (
    DOMAIN,
    MELITTA_SETTING_TABLES,
    melitta_timer_options,
    PROFILE_NAMES,
    RECIPE_NAMES,
    RecipeId,
    Aroma,
    ComponentProcess,
    DirectKeyCategory,
    Intensity,
    Temperature,
    Shots,
    MachineType,
    get_available_recipes,
    get_user_profile_count,
)
from .entity import RememberedSetting, MelittaDeviceMixin, MelittaLocalControl
from .milk_mode import MILK_MODES, milk_mode_from_shots
from .protocol import RecipeComponent
from .ui_contract import build_icon_spec, component_to_tokens, configured_recipe_identity


PARALLEL_UPDATES = 0  # BLE: single connection, serialize via locks

# Freestyle option lists
_PROCESS_OPTIONS = ["coffee", "milk", "water"]
_PROCESS_OPTIONS_WITH_NONE = ["none", "coffee", "milk", "water"]
_INTENSITY_OPTIONS = ["very_mild", "mild", "medium", "strong", "very_strong"]
_AROMA_OPTIONS = ["standard", "intense"]
_TEMPERATURE_OPTIONS = ["cold", "normal", "high"]
_SHOTS_OPTIONS = ["none", "one", "two", "three"]
# Bean hopper selection — only meaningful on dual-hopper Barista TS.
_BLEND_OPTIONS = ["hopper_1", "hopper_2"]

_LOGGER = logging.getLogger("melitta_barista")

_PROCESS_NAMES = {
    ComponentProcess.NONE: "none",
    ComponentProcess.COFFEE: "coffee",
    ComponentProcess.STEAM: "milk",
    ComponentProcess.WATER: "water",
}

_INTENSITY_NAMES = {
    Intensity.VERY_MILD: "very_mild",
    Intensity.MILD: "mild",
    Intensity.MEDIUM: "medium",
    Intensity.STRONG: "strong",
    Intensity.VERY_STRONG: "very_strong",
}

_AROMA_NAMES = {
    Aroma.STANDARD: "standard",
    Aroma.INTENSE: "intense",
}

_TEMPERATURE_NAMES = {
    Temperature.COLD: "cold",
    Temperature.NORMAL: "normal",
    Temperature.HIGH: "high",
}

_SHOTS_NAMES = {
    Shots.NONE: "none",
    Shots.ONE: "one",
    Shots.TWO: "two",
    Shots.THREE: "three",
}


_DK_CATEGORY_NAMES: dict[int, str] = {
    DirectKeyCategory.ESPRESSO: "Espresso",
    DirectKeyCategory.CAFE_CREME: "Café Crème",
    DirectKeyCategory.CAPPUCCINO: "Cappuccino",
    DirectKeyCategory.LATTE_MACCHIATO: "Latte Macchiato",
    DirectKeyCategory.MILK: "Milk",
    DirectKeyCategory.MILK_FROTH: "Milk Froth",
    DirectKeyCategory.WATER: "Hot Water",
}


def _component_attrs(comp: RecipeComponent, prefix: str) -> dict[str, str | int]:
    """Convert a RecipeComponent to entity attribute dict."""
    return {
        f"{prefix}_process": _PROCESS_NAMES.get(comp.process, str(comp.process)),
        f"{prefix}_intensity": _INTENSITY_NAMES.get(comp.intensity, str(comp.intensity)),
        f"{prefix}_aroma": _AROMA_NAMES.get(comp.aroma, str(comp.aroma)),
        f"{prefix}_temperature": _TEMPERATURE_NAMES.get(comp.temperature, str(comp.temperature)),
        f"{prefix}_shots": _SHOTS_NAMES.get(comp.shots, comp.shots),
        f"{prefix}_portion_ml": comp.portion_ml,
    }


# Reverse lookup: name -> RecipeId
_NAME_TO_RECIPE: dict[str, RecipeId] = {
    name: rid for rid, name in RECIPE_NAMES.items()
}


def _recipe_display_attrs(recipe) -> dict:
    """Derive the ``recipes``-table entry for a raw MachineRecipe.

    The recipe_id identifies the slot even when the display name changes.
    UI Contract v1 (Zone I-C): both components flatten into token-level
    scalar ``c1_``/``c2_`` keys via ``ui_contract.component_to_tokens``
    — byte-identical to the legacy output, plus the per-component
    ``blend`` token, which is omitted for wire byte 0 / unknown bytes
    (spec §3.2). The structured ``icon`` IconSpec (spec §4) is attached
    here too; it is safe only because these dicts live inside the
    recorder-excluded ``recipes`` attribute — the top-level flattening
    in ``extra_state_attributes`` keeps scalars only.
    """
    c1 = component_to_tokens(recipe.component1)
    c2 = component_to_tokens(recipe.component2)
    attrs: dict = {"recipe_id": int(recipe.recipe_id)}
    for prefix, tokens in (("c1", c1), ("c2", c2)):
        for key, value in tokens.items():
            attrs[f"{prefix}_{key}"] = value
    attrs["icon"] = build_icon_spec([c1, c2])
    return attrs


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up select entities for the configured coffee machine."""
    client: CoffeeMachineClient = entry.runtime_data
    name = entry.data.get(CONF_NAME) or f"{client.brand.brand_name} Coffee Machine"

    entities: list = []
    if "HC" in client.brand.supported_extensions:
        entities.extend([
            MelittaRecipeSelect(client, entry, name),
            MelittaProfileSelect(client, entry, name),
        ])
    # Brand capability-driven settings selects (Nivona + future brands).
    # Generic capability-driven settings selects — register for brands
    # whose families publish a non-empty `caps.settings` tuple (Nivona).
    # Melitta exposes settings via its legacy MelittaSettingSwitch /
    # hand-coded number entities and leaves `caps.settings = ()`, so
    # this block naturally skips it.
    caps = client.capabilities or resolve_caps_from_scanner(
        hass, entry.data.get(CONF_ADDRESS, ""), client.brand,
        entry.options.get(CONF_FAMILY_OVERRIDE),
    )
    added_ids: set[str] = set()
    history = entry_history(hass, entry)
    if (client.capabilities is None and history and history.family and caps
            and caps.family_key != history.family):
        caps = None
    setting_entities = {}

    def capability_entities(resolved: MachineCapabilities | None) -> list:
        """Build missing controls once model capabilities are available."""
        entities: list = []
        if resolved is not None:
            registry = er.async_get(hass)
            for key in resolved.unsupported_setting_keys:
                entity_id = registry.async_get_entity_id("select", DOMAIN, f"{client.address}_setting_{key}")
                entity = registry.async_get(entity_id) if entity_id else None
                if entity is not None and entity.config_entry_id == entry.entry_id and entity.disabled_by is None:
                    registry.async_update_entity(entity.entity_id, disabled_by=er.RegistryEntryDisabler.INTEGRATION)
            if resolved.supports_brew_overrides and resolved.brew_profile_recipe_ids:
                entities.append(
                    NivonaBrewProfileSelect(client, entry, name, resolved.brew_profile_options),
                )
        descriptors = {d.key: d for d in resolved.settings} if resolved else {}
        if history is not None and client.capabilities is None:
            descriptors.update({d.key: d for d in history.descriptors.values()})
        for descriptor in descriptors.values():
            if not descriptor.options:
                continue
            existing = setting_entities.get(descriptor.key)
            if existing is None:
                entity = BrandSettingSelect(client, entry, name, descriptor)
                setting_entities[descriptor.key] = entity
                entities.append(entity)
            elif existing._desc != descriptor:
                existing.set_descriptor(descriptor)
        missing = [entity for entity in entities if entity.unique_id not in added_ids]
        added_ids.update(entity.unique_id for entity in missing)
        return missing

    entities.extend(capability_entities(caps))

    @callback
    def on_connected(connected: bool) -> None:
        """Add settings discovered after an offline startup."""
        if connected and client.capabilities is not None:
            if missing := capability_entities(client.capabilities):
                async_add_entities(missing)

    client.add_connection_callback(on_connected)
    entry.async_on_unload(lambda: client.remove_connection_callback(on_connected))

    # HE-selector brew recipe select — for brands that brew via HE
    # selector instead of HC opcode. Recipe list is fetched from
    # capabilities at the time HA renders options (or dynamically on
    # each update if caps aren't resolved yet at setup time).
    if "HC" not in client.brand.supported_extensions:
        entities.append(NivonaRecipeSelect(client, entry, name))

    if "HJ" in client.brand.supported_extensions:
        entities.extend(
            MelittaTimerSelect(client, entry, name, row)
            for row in MELITTA_SETTING_TABLES if row["control"] == "select"
        )
        entities.extend([
            MelittaMilkModeSelect(client, entry, name, 1),
            MelittaMilkModeSelect(client, entry, name, 2),
            # Freestyle parameter selects
            MelittaFreestyleSelect(client, entry, name, "process_1", "Process 1", "mdi:coffee", _PROCESS_OPTIONS, "freestyle_process1"),
            MelittaFreestyleSelect(client, entry, name, "intensity_1", "Intensity 1", "mdi:gauge", _INTENSITY_OPTIONS, "freestyle_intensity1"),
            MelittaFreestyleSelect(client, entry, name, "aroma_1", "Aroma 1", "mdi:scent", _AROMA_OPTIONS, "freestyle_aroma1"),
            MelittaFreestyleSelect(client, entry, name, "temperature_1", "Temperature 1", "mdi:thermometer", _TEMPERATURE_OPTIONS, "freestyle_temperature1"),
            MelittaFreestyleSelect(client, entry, name, "shots_1", "Shots 1", "mdi:numeric", _SHOTS_OPTIONS, "freestyle_shots1"),
            MelittaFreestyleSelect(client, entry, name, "process_2", "Process 2", "mdi:coffee-outline", _PROCESS_OPTIONS_WITH_NONE, "freestyle_process2"),
            MelittaFreestyleSelect(client, entry, name, "intensity_2", "Intensity 2", "mdi:gauge", _INTENSITY_OPTIONS, "freestyle_intensity2"),
            MelittaFreestyleSelect(client, entry, name, "aroma_2", "Aroma 2", "mdi:scent", _AROMA_OPTIONS, "freestyle_aroma2"),
            MelittaFreestyleSelect(client, entry, name, "temperature_2", "Temperature 2", "mdi:thermometer", _TEMPERATURE_OPTIONS, "freestyle_temperature2"),
            MelittaFreestyleSelect(client, entry, name, "shots_2", "Shots 2", "mdi:numeric", _SHOTS_OPTIONS, "freestyle_shots2"),
        ])
        # Bean hopper selection — only on dual-hopper machines. Mirror the
        # TS_ONLY gating used for switches: show on a confirmed TS and on an
        # as-yet-unknown machine type, hide only on a confirmed single-hopper
        # Barista T (which has no second hopper to select).
        if client.machine_type != MachineType.BARISTA_T:
            entities.extend([
                MelittaFreestyleSelect(client, entry, name, "blend_1", "Bean Hopper 1", "mdi:silo", _BLEND_OPTIONS, "freestyle_blend1"),
                MelittaFreestyleSelect(client, entry, name, "blend_2", "Bean Hopper 2", "mdi:silo", _BLEND_OPTIONS, "freestyle_blend2"),
            ])
    async_add_entities(entities)


class MelittaRecipeSelect(MelittaLocalControl, SelectEntity):
    """Select and brew a recipe."""

    _attr_has_entity_name = True
    _attr_name = "Recipe"
    _attr_icon = "mdi:coffee-maker-outline"
    # The full recipe table is exposed live for the card/app but is too large
    # for the recorder's 16 KB attribute cap. Keep it out of history (#13).
    _unrecorded_attributes = frozenset({"recipes"})
    _client_attr = "selected_recipe"

    def __init__(
        self,
        client: CoffeeMachineClient,
        entry: ConfigEntry,
        machine_name: str,
    ) -> None:
        self._client = client
        self._entry = entry
        self._machine_name = machine_name
        self._selected: str | None = None
        self._all_recipes: dict[str, dict[str, str | int]] = {}
        available = get_available_recipes(client.machine_type)
        self._attr_options = [
            RECIPE_NAMES[r] for r in available if r in RECIPE_NAMES
        ]

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_recipe_select"

    @property
    def current_option(self) -> str | None:
        return self._selected

    @property
    def available(self) -> bool:
        return self._client.connected

    @property
    def extra_state_attributes(self) -> dict:
        """Selected-recipe scalars flattened top-level + full recipes table.

        Recorder guard (UI Contract §7.1 I-C): only ``recipes`` is
        recorder-excluded, so the selected recipe's dict is flattened to
        the top level scalar-only (the ``c1_``/``c2_`` token keys);
        structured extras like ``icon`` stay exclusively inside
        ``recipes`` and never reach recorded top-level attributes.
        """
        attrs: dict = {}
        # Include scalar details of the selected recipe
        if self._selected and self._selected in self._all_recipes:
            attrs.update({
                key: value
                for key, value in self._all_recipes[self._selected].items()
                if isinstance(value, (str, int, float, bool))
            })
        # Expose all preloaded recipes for external consumers (PWA app)
        if self._all_recipes:
            attrs["recipes"] = self._all_recipes
        return attrs

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        saved = await self.async_get_last_control_value()
        recipe_id = (
            _NAME_TO_RECIPE.get(saved) if isinstance(saved, str)
            else saved if isinstance(saved, int) and not isinstance(saved, bool)
            else None
        )
        name = RECIPE_NAMES.get(recipe_id)
        if name in self.options:
            self._selected = name
            self._client.selected_recipe = RecipeId(recipe_id)
        self._client.add_connection_callback(self._on_connection_change)
        self._client.add_recipe_refresh_callback(self._on_recipe_refresh)

    async def async_will_remove_from_hass(self) -> None:
        self._client.remove_connection_callback(self._on_connection_change)
        self._client.remove_recipe_refresh_callback(self._on_recipe_refresh)

    @callback
    def _on_connection_change(self, connected: bool) -> None:
        if connected:
            self.hass.async_create_task(self._preload_recipes())
        self.async_write_ha_state()

    @callback
    def _on_recipe_refresh(self, recipe_id: int, recipe) -> None:
        """Update displayed attributes after any confirmed recipe refresh.

        The client cache (``client.base_recipes``) is updated before this
        callback fires; the entity only derives display attrs from it.
        """
        name = RECIPE_NAMES.get(recipe_id)
        if name is None:
            return
        cached = self._client.base_recipes.get(int(recipe_id), recipe)
        self._all_recipes[name] = _recipe_display_attrs(cached)
        self.async_write_ha_state()

    async def _preload_recipes(self) -> None:
        """Fill the client base-recipe cache and derive display attrs from it.

        Reads always target profile-0 base recipes; the raw MachineRecipe
        objects land in ``client.base_recipes`` (UI Contract §7.1 Zone
        I-A0) as a side effect of ``read_recipe``, and this entity only
        flattens the cached objects into its legacy attribute dicts.
        """
        _LOGGER.info("Preloading %d base recipes...", len(self._attr_options))
        for option in self._attr_options:
            recipe_id = _NAME_TO_RECIPE.get(option)
            if recipe_id is None:
                continue
            try:
                await self._client.read_recipe(int(recipe_id))
            except (BleakError, OSError, asyncio.TimeoutError):
                _LOGGER.debug("Failed to preload recipe %s", option)
        for recipe_id, recipe in self._client.base_recipes.items():
            name = RECIPE_NAMES.get(recipe_id)
            if name is not None and name in self._attr_options:
                self._all_recipes[name] = _recipe_display_attrs(recipe)
        _LOGGER.info("Preloaded %d/%d base recipes", len(self._all_recipes), len(self._attr_options))
        self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        """Select a recipe."""
        self._selected = option
        recipe_id = _NAME_TO_RECIPE.get(option)
        self._client.selected_recipe = recipe_id
        self.async_write_ha_state()

        # If recipe not in cache, read it now (always base recipe); the
        # read fills client.base_recipes, which we derive attrs from.
        if option not in self._all_recipes and recipe_id is not None and self._client.connected:
            await self._client.read_recipe(int(recipe_id))
            cached = self._client.base_recipes.get(int(recipe_id))
            if cached is not None:
                self._all_recipes[option] = _recipe_display_attrs(cached)
                self.async_write_ha_state()


class MelittaProfileSelect(MelittaLocalControl, SelectEntity):
    """Select the active user profile."""

    _attr_has_entity_name = True
    _attr_name = "Profile"
    _attr_icon = "mdi:account-circle"
    # The DirectKey recipe table (8 profiles × 7 categories) is exposed live
    # for the card/app but blows past the recorder's 16 KB attribute cap.
    # Keep it out of history (#13).
    _unrecorded_attributes = frozenset(
        {"directkey_recipes", "directkey_drinks", "directkey_blends"}
    )
    _client_attr = "active_profile"

    def __init__(
        self,
        client: CoffeeMachineClient,
        entry: ConfigEntry,
        machine_name: str,
    ) -> None:
        self._client = client
        self._entry = entry
        self._machine_name = machine_name
        self._profile_count = get_user_profile_count(client.machine_type)

    def _build_options(self) -> list[str]:
        """Build profile options from client data."""
        names = self._client.profile_names
        opts = [names.get(0, PROFILE_NAMES[0])]
        for i in range(1, self._profile_count + 1):
            opts.append(names.get(i, f"Profile {i}"))
        return opts

    @property
    def options(self) -> list[str]:
        return self._build_options()

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_profile_select"

    @property
    def current_option(self) -> str | None:
        opts = self._build_options()
        idx = self._client.active_profile
        if 0 <= idx < len(opts):
            return opts[idx]
        return opts[0]

    @property
    def available(self) -> bool:
        return self._client.connected

    @property
    def extra_state_attributes(self) -> dict:
        """Serve drink identities and bean choice beside the frozen recipe data."""
        attrs: dict = {"active_profile": self._client.active_profile}
        drinks: dict[int, dict] = {}
        blends: dict[int, dict] = {}
        dk = self._client.directkey_recipes
        if dk:
            dk_out: dict[int, dict[str, dict]] = {}
            for pid, categories in dk.items():
                dk_out[pid] = {}
                drinks[pid] = {}
                blends[pid] = {}
                for cat_int, recipe in categories.items():
                    cat_name = _DK_CATEGORY_NAMES.get(cat_int, str(cat_int))
                    entry: dict[str, str | int] = {"category": cat_int}
                    entry.update(_component_attrs(recipe.component1, "c1"))
                    entry.update(_component_attrs(recipe.component2, "c2"))
                    dk_out[pid][cat_name] = entry
                    try:
                        token = DirectKeyCategory(cat_int).name.lower()
                    except ValueError:
                        continue
                    drinks[pid][token] = configured_recipe_identity(recipe.recipe_type)
                    blends[pid][token] = {
                        "c1": component_to_tokens(recipe.component1).get("blend"),
                        "c2": component_to_tokens(recipe.component2).get("blend"),
                    }
                dk_out[pid] = dict(sorted(dk_out[pid].items()))
            attrs["directkey_recipes"] = dk_out
        attrs["directkey_drinks"] = drinks
        attrs["directkey_blends"] = blends
        return attrs

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        saved = await self.async_get_last_control_value("active_profile")
        if type(saved) is int and 0 <= saved <= self._profile_count:
            self._client.active_profile = saved
        self._client.add_connection_callback(self._on_connection_change)
        self._client.add_profile_callback(self._on_profile_data_change)

    async def async_will_remove_from_hass(self) -> None:
        self._client.remove_connection_callback(self._on_connection_change)
        self._client.remove_profile_callback(self._on_profile_data_change)

    @callback
    def _on_connection_change(self, connected: bool) -> None:
        self.async_write_ha_state()

    @callback
    def _on_profile_data_change(self) -> None:
        self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        """Select the active profile."""
        opts = self._build_options()
        try:
            idx = opts.index(option)
        except ValueError:
            idx = 0
        self._client.active_profile = idx
        _LOGGER.info("Active profile set to %d (%s)", idx, option)
        self.async_write_ha_state()


class MelittaFreestyleSelect(MelittaLocalControl, SelectEntity):
    """Select a local recipe parameter and refresh its dependent controls."""

    _attr_has_entity_name = True

    def __init__(
        self,
        client: CoffeeMachineClient,
        entry: ConfigEntry,
        machine_name: str,
        key: str,
        label: str,
        icon: str,
        options: list[str],
        client_attr: str,
    ) -> None:
        self._client = client
        self._entry = entry
        self._machine_name = machine_name
        self._key = key
        self._client_attr = client_attr
        self._attr_name = f"Freestyle {label}"
        self._attr_icon = icon
        self._attr_options = list(options)

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_freestyle_{self._key}"

    @property
    def current_option(self) -> str | None:
        return getattr(self._client, self._client_attr, self._attr_options[0])

    @property
    def available(self) -> bool:
        return self._client.connected

    @property
    def _control_signal(self) -> str:
        return f"melitta_barista_freestyle_{self._entry.entry_id}"

    async def async_added_to_hass(self) -> None:
        """Restore the raw choice and subscribe to local sibling updates."""
        await super().async_added_to_hass()
        saved = await self.async_get_last_control_value()
        if isinstance(saved, str) and saved in self.options:
            setattr(self._client, self._client_attr, saved)
        self._client.add_connection_callback(self._on_connection_change)
        self.async_on_remove(async_dispatcher_connect(
            self.hass, self._control_signal, self._on_local_change,
        ))
        async_dispatcher_send(self.hass, self._control_signal)

    async def async_will_remove_from_hass(self) -> None:
        self._client.remove_connection_callback(self._on_connection_change)

    @callback
    def _on_connection_change(self, connected: bool) -> None:
        self.async_write_ha_state()

    @callback
    def _on_local_change(self) -> None:
        self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        """Set this parameter; an explicit legacy shots edit wins over a mode."""
        setattr(self._client, self._client_attr, option)
        if self._client_attr in ("freestyle_shots1", "freestyle_shots2"):
            slot = self._client_attr[-1]
            setattr(self._client, f"freestyle_milk_mode{slot}", None)
        self.async_write_ha_state()
        if self.hass is not None:
            async_dispatcher_send(self.hass, self._control_signal)

class MelittaMilkModeSelect(MelittaFreestyleSelect):
    """Edit milk preparation independently of the stored coffee shots choice."""

    def __init__(
        self, client: CoffeeMachineClient, entry: ConfigEntry,
        machine_name: str, slot: int,
    ) -> None:
        super().__init__(
            client, entry, machine_name, f"milk_mode_{slot}",
            f"Milk Mode {slot}", "mdi:cup", list(MILK_MODES),
            f"freestyle_milk_mode{slot}",
        )
        self._shots_attr = f"freestyle_shots{slot}"
        self._process_attr = f"freestyle_process{slot}"
        self._attr_translation_key = f"freestyle_milk_mode_{slot}"

    @property
    def current_option(self) -> str:
        """Show an explicit mode or the existing recipe's unmodified mode."""
        override = getattr(self._client, self._client_attr, None)
        if isinstance(override, str) and override in MILK_MODES:
            return override
        return milk_mode_from_shots(getattr(self._client, self._shots_attr, "one"))

    @property
    def extra_state_attributes(self) -> dict[str, str | None]:
        """Expose the optional override separately from the derived state."""
        override = getattr(self._client, self._client_attr, None)
        return {"milk_mode": override if isinstance(override, str) and override in MILK_MODES else None}

    @property
    def available(self) -> bool:
        """Milk preparation applies only to a connected milk component."""
        return self._client.connected and getattr(self._client, self._process_attr, None) == "milk"


# ---------------------------------------------------------------------------
# Brand capability-driven generic setting select
# (used for Nivona; Melitta has its own hand-tailored entities)
# ---------------------------------------------------------------------------

class BrandSettingSelect(RememberedSetting, SelectEntity):
    """Generic setting select driven by a ``SettingDescriptor`` tuple from
    the active BrandProfile's capabilities. Reads via HR, writes via HW."""

    _attr_has_entity_name = True
    _attr_entity_category = None

    def __init__(
        self, client: CoffeeMachineClient, entry: ConfigEntry, name: str,
        descriptor: SettingDescriptor, *, translated_name: bool = False,
    ) -> None:
        self._client = client
        self._entry = entry
        self._machine_name = name
        self._desc = descriptor
        self._setting_id = descriptor.setting_id
        self._value_code: int | None = None
        if not translated_name:
            self._attr_name = (
                "Automatic switch-on" if descriptor.key == "auto_on_deactivated"
                else descriptor.title
            )
        self._attr_translation_key = descriptor.key

    def set_descriptor(self, descriptor: SettingDescriptor) -> None:
        """Replace an offline descriptor with the live model's options."""
        self._desc = descriptor
        self._setting_id = descriptor.setting_id
        self._value_code = None

    @property
    def available(self) -> bool:
        """Only show an offline preset if its label can be decoded."""
        return super().available and (self._client.connected or self.current_option is not None)

    @property
    def _setting_options(self) -> tuple[tuple[int, str], ...]:
        return self._desc.options

    @property
    def _label_to_code(self) -> dict[str, int]:
        return {label: code for code, label in self._setting_options}

    @property
    def options(self) -> list[str]:
        """Selectable labels for the currently connected machine."""
        return [label for _, label in self._setting_options]

    @property
    def suggested_object_id(self) -> str | None:
        """Keep the established ID basis when correcting the AutoOn label."""
        if self._desc.key == "auto_on_deactivated":
            return self._desc.title
        return super().suggested_object_id

    @property
    def unique_id(self) -> str:
        return f"{self._client.address}_setting_{self._desc.key}"

    @property
    def icon(self) -> str:
        return "mdi:tune"

    @property
    def current_option(self) -> str | None:
        if self._value_code is None:
            return None
        # Low-16-bit decode per upstream (ReadSettingAsync rule)
        code = self._value_code & 0xFFFF
        return dict(self._setting_options).get(code)

    async def async_added_to_hass(self) -> None:
        if (saved := self._reading.get("value")) is not None:
            self._value_code = int(saved)
        await super().async_added_to_hass()
        if self._client.connected:
            await self._refresh()

    async def async_will_remove_from_hass(self) -> None:
        self._client.remove_connection_callback(self._on_connection_change)

    @callback
    def _on_connection_change(self, connected: bool) -> None:
        super()._on_connection_change(connected)
        if connected:
            self.hass.async_create_task(self._refresh())
        self.async_write_ha_state()

    async def _refresh(self) -> None:
        try:
            value = await self._read_setting(self._client.read_setting, self._desc.setting_id)
            if value is not None:
                self._value_code = value
                self.async_write_ha_state()
        except (BleakError, OSError, asyncio.TimeoutError):
            _LOGGER.debug(
                "BrandSettingSelect %s refresh failed", self._desc.key, exc_info=True,
            )

    async def async_select_option(self, option: str) -> None:
        """Write a validated setting code and surface model-domain errors."""
        self._require_write()
        code = self._label_to_code.get(option)
        if code is None:
            _LOGGER.warning("Unknown option %s for %s", option, self._desc.key)
            return
        try:
            success = await self._write_setting(self._client.write_setting, self._desc.setting_id, code)
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        except (BleakError, OSError, asyncio.TimeoutError):
            _LOGGER.exception("BLE error writing %s", self._desc.key)
            return
        if success:
            self._value_code = code
            self.async_write_ha_state()
        else:
            _LOGGER.warning(
                "Machine rejected %s=%s (NACK/timeout)", self._desc.key, option,
            )


class MelittaTimerSelect(BrandSettingSelect):
    """Select a supported inactivity delay on a Melitta machine."""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, client: CoffeeMachineClient, entry: ConfigEntry, name: str, row: dict) -> None:
        descriptor = SettingDescriptor(row["id"], row["setting"], row["name"], row["options"])
        super().__init__(client, entry, name, descriptor, translated_name=True)
        self._timer_icon = row["icon"]

    @property
    def suggested_object_id(self) -> str:
        """Keep the setting suffix stable across dashboard languages."""
        return self._desc.key

    @property
    def icon(self) -> str:
        """Icon shared with the settings contract."""
        return self._timer_icon

    @property
    def _setting_options(self) -> tuple[tuple[int, str], ...]:
        firmware = self._client.firmware_version
        if not firmware and not self._client.connected:
            history = entry_history(self.hass, self._entry)
            if history is not None:
                firmware = history.identity.get("firmware", {}).get("value")
        return melitta_timer_options(self._desc.setting_id, firmware)

    @property
    def current_option(self) -> str | None:
        """Map the complete register value to its preset."""
        return dict(self._setting_options).get(self._value_code)


class NivonaRecipeSelect(MelittaDeviceMixin, SelectEntity):
    """Recipe selector for Nivona (no HC/HJ — picks recipe_id for HE brew).

    Recipe list comes from capabilities.recipes which is resolved lazily
    after first BLE connect. We expose a placeholder option until ready.
    """

    _attr_has_entity_name = True
    _attr_name = "Recipe"
    _attr_icon = "mdi:coffee-maker-outline"
    _attr_should_poll = True  # poll periodically until caps resolve

    def __init__(self, client: CoffeeMachineClient, entry: ConfigEntry, machine_name: str) -> None:
        self._client = client
        self._entry = entry
        self._machine_name = machine_name
        self._attr_unique_id = f"{client.address}_nivona_recipe_select"
        self._attr_options = ["(loading...)"]
        self._attr_current_option = "(loading...)"

    def _refresh_options(self) -> None:
        caps = self._client.capabilities
        if caps and caps.recipes:
            new_opts = [r.name for r in caps.recipes]
            if new_opts != self._attr_options:
                self._attr_options = new_opts
                if self._attr_current_option not in new_opts:
                    self._attr_current_option = new_opts[0]
                self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self._refresh_options()

    async def async_update(self) -> None:
        self._refresh_options()

    @property
    def available(self) -> bool:
        caps = self._client.capabilities
        return bool(caps and caps.recipes)

    async def async_select_option(self, option: str) -> None:
        self._refresh_options()
        if option in self._attr_options:
            self._attr_current_option = option
            self.async_write_ha_state()

    @property
    def selected_recipe_id(self) -> int | None:
        caps = self._client.capabilities
        if not (caps and caps.recipes) or self._attr_current_option is None:
            return None
        for r in caps.recipes:
            if r.name == self._attr_current_option:
                return r.recipe_id
        return None



class NivonaBrewProfileSelect(MelittaDeviceMixin, RestoreEntity, SelectEntity):
    """Choose the flow profile for temporary coffee recipes."""

    _attr_has_entity_name = True
    _attr_translation_key = "brew_aroma_profile"
    _attr_icon = "mdi:scent"
    _attr_entity_category = EntityCategory.CONFIG
    _attr_should_poll = False
    _attr_current_option = "default"

    def __init__(
        self,
        client: CoffeeMachineClient,
        entry: ConfigEntry,
        machine_name: str,
        initial_options: tuple[tuple[int, str], ...],
    ) -> None:
        self._client = client
        self._entry = entry
        self._machine_name = machine_name
        self._initial_options = initial_options
        self._attr_unique_id = f"{client.address}_brew_profile"

    @property
    def available(self) -> bool:
        """Expose the control while the resolved model supports flow profiles."""
        caps = self._client.capabilities
        return bool(caps and caps.supports_brew_overrides and caps.brew_profile_recipe_ids)

    @property
    def options(self) -> list[str]:
        """Return the model's profile tokens and the default selection."""
        caps = self._client.capabilities
        options = caps.brew_profile_options if caps is not None else self._initial_options
        return ["default", *(option for _, option in options)]

    async def async_added_to_hass(self) -> None:
        """Restore the local profile and listen for override resets."""
        from .number import _override_reset_event_type  # noqa: PLC0415

        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last and last.state in self.options:
            self._attr_current_option = last.state
        self.async_on_remove(
            self.hass.bus.async_listen(
                _override_reset_event_type(self._attr_unique_id), self._reset,
            ),
        )
        self._client.add_connection_callback(self._on_connection_change)
        self.async_on_remove(
            lambda: self._client.remove_connection_callback(self._on_connection_change),
        )

    @callback
    def _reset(self, _event: Event) -> None:
        self._attr_current_option = "default"
        self.async_write_ha_state()

    @callback
    def _on_connection_change(self, _connected: bool) -> None:
        if self._attr_current_option not in self.options:
            self._attr_current_option = "default"
        self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        """Save the chosen profile locally for the next brew."""
        if not self.available or option not in self.options:
            raise ServiceValidationError("Unsupported brew aroma profile")
        self._attr_current_option = option
        self.async_write_ha_state()
