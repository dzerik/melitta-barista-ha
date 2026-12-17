"""NICR 6xx family — selectors, settings, stats, layouts, capabilities.

The 6xx hardware exposes a 6-recipe palette (no separate macchiato /
caffè latte slots), the smallest setting set (5 entries, same as 700),
and gaps at counter ids 202 / 205 because those recipes don't exist.
Brews use ``brew_command_mode = 0x0B`` like every non-8000 family.
"""

from __future__ import annotations

from ..base import (
    MachineCapabilities,
    RecipeDescriptor,
    RecipeFieldLayout,
)
from ...protocol_catalog import nivona_registers

RECIPES: tuple[RecipeDescriptor, ...] = (
    RecipeDescriptor(0, "Espresso", "espresso", name_key="espresso"),
    RecipeDescriptor(1, "Coffee", "coffee", name_key="coffee"),
    RecipeDescriptor(2, "Americano", "americano", name_key="americano"),
    RecipeDescriptor(3, "Cappuccino", "cappuccino", name_key="cappuccino"),
    RecipeDescriptor(4, "Frothy Milk", "milk_drink", name_key="frothy_milk"),
    RecipeDescriptor(5, "Hot Water", "water", name_key="hot_water"),
)


SETTINGS, STATS = nivona_registers("600")


STANDARD_LAYOUT = RecipeFieldLayout(
    family_key="600",
    strength_offset=1, profile_offset=2, temperature_offset=3,
    two_cups_offset=4, coffee_amount_offset=5, water_amount_offset=6,
    milk_foam_amount_offset=8, preparation_offset=9,
)


MYCOFFEE_LAYOUT = RecipeFieldLayout(
    family_key="600",
    enabled_offset=0, icon_offset=1, name_offset=2, type_offset=3,
    strength_offset=4, profile_offset=5, temperature_offset=6,
    two_cups_offset=7, coffee_amount_offset=8, water_amount_offset=9,
    milk_foam_amount_offset=11, preparation_offset=12,
)



# Generic Eugster HR setting IDs no Nivona family implements over BLE.
# 15 = MachineSettingId.LANGUAGE — verified dead on a live NICR 790
# (issue #10): reads never answer, writes are silently ignored. Shared by
# every Nivona family literal; Melitta keeps the field at its default.
UNSUPPORTED_GENERIC_SETTINGS: frozenset[int] = frozenset({15})

CAPABILITIES = MachineCapabilities(
    unsupported_generic_setting_ids=UNSUPPORTED_GENERIC_SETTINGS,
    family_key="600",
    model_name="Nivona NICR 6xx",
    supports_recipe_writes=False,
    supports_stats=False,
    supports_factory_reset=True,
    supports_brew_overrides=True,
    my_coffee_slots=1,
    strength_levels=3,
    has_aroma_balance=False,
    brew_command_mode=0x0B,
    # UI Contract §6.2.6: no Nivona family has hardware-verified process
    # start codes yet (issue #36) — empty tuple = nothing verified.
    verified_maintenance_processes=(),
    recipes=RECIPES,
    settings=SETTINGS,
    stats=STATS,
)


# Aggregated view consumed by the package-level dispatch loop in
# ``nivona/__init__.py``. Each family key maps to the 6-tuple of
# (recipes, settings, stats, standard_layout, mycoffee_layout,
# capabilities) used to build the dispatch dicts.
EXPORTS: dict[str, dict] = {
    "600": {
        "recipes": RECIPES,
        "settings": SETTINGS,
        "stats": STATS,
        "standard_layout": STANDARD_LAYOUT,
        "mycoffee_layout": MYCOFFEE_LAYOUT,
        "capabilities": CAPABILITIES,
    },
}
