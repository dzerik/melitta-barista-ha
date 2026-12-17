"""NICR 7xx + 79x families — selectors, settings, stats, layouts, capabilities.

The 700 family and 79x are protocol-siblings: identical recipe-layout,
identical setting register set apart from the 79X drop of off-rinse
(id 103), and the same 105 filter-dependency. Stat tables differ in
recipe-counter labels — 700 has "Creme" (id 201) and a Cappuccino slot;
79X has "Kaffee" and lacks selector 204.
"""

from __future__ import annotations

from ._family_600 import UNSUPPORTED_GENERIC_SETTINGS

from ..base import (
    MachineCapabilities,
    RecipeDescriptor,
    RecipeFieldLayout,
)
from ...protocol_catalog import nivona_registers

RECIPES_700: tuple[RecipeDescriptor, ...] = (
    RecipeDescriptor(0, "Espresso", "espresso", name_key="espresso"),
    RecipeDescriptor(1, "Cream", "coffee", name_key="cream"),
    RecipeDescriptor(2, "Lungo", "coffee", name_key="lungo"),
    RecipeDescriptor(3, "Americano", "americano", name_key="americano"),
    RecipeDescriptor(4, "Cappuccino", "cappuccino", name_key="cappuccino"),
    RecipeDescriptor(5, "Latte Macchiato", "milk_drink", name_key="latte_macchiato"),
    RecipeDescriptor(6, "Milk", "milk_drink", name_key="milk"),
    RecipeDescriptor(7, "Hot Water", "water", name_key="hot_water"),
)

RECIPES_79X: tuple[RecipeDescriptor, ...] = (
    RecipeDescriptor(0, "Espresso", "espresso", name_key="espresso"),
    RecipeDescriptor(1, "Coffee", "coffee", name_key="coffee"),
    RecipeDescriptor(2, "Americano", "americano", name_key="americano"),
    RecipeDescriptor(3, "Cappuccino", "cappuccino", name_key="cappuccino"),
    RecipeDescriptor(5, "Latte Macchiato", "milk_drink", name_key="latte_macchiato"),
    RecipeDescriptor(6, "Milk", "milk_drink", name_key="milk"),
    RecipeDescriptor(7, "Hot Water", "water", name_key="hot_water"),
)


SETTINGS_700, STATS_700 = nivona_registers("700")
SETTINGS_79X, STATS_79X = nivona_registers("79x")


STANDARD_LAYOUT_700 = RecipeFieldLayout(
    family_key="700",
    strength_offset=1, profile_offset=2, temperature_offset=3,
    two_cups_offset=4, coffee_amount_offset=5, water_amount_offset=6,
    milk_amount_offset=7, milk_foam_amount_offset=8,
)

STANDARD_LAYOUT_79X = RecipeFieldLayout(
    family_key="79x",
    strength_offset=1, profile_offset=2, temperature_offset=3,
    two_cups_offset=4, coffee_amount_offset=5, water_amount_offset=6,
    milk_amount_offset=7, milk_foam_amount_offset=8,
)


MYCOFFEE_LAYOUT_700 = RecipeFieldLayout(
    family_key="700",
    enabled_offset=0, icon_offset=1, name_offset=2, type_offset=3,
    strength_offset=4, profile_offset=5, temperature_offset=6,
    two_cups_offset=7, coffee_amount_offset=8, water_amount_offset=9,
    milk_amount_offset=10, milk_foam_amount_offset=11,
)

MYCOFFEE_LAYOUT_79X = RecipeFieldLayout(
    family_key="79x",
    enabled_offset=0, icon_offset=1, name_offset=2, type_offset=3,
    strength_offset=4, profile_offset=5, temperature_offset=6,
    two_cups_offset=7, coffee_amount_offset=8, water_amount_offset=9,
    milk_amount_offset=10, milk_foam_amount_offset=11,
)


CAPABILITIES_700 = MachineCapabilities(
    unsupported_generic_setting_ids=UNSUPPORTED_GENERIC_SETTINGS,
    family_key="700",
    model_name="Nivona NICR 7xx",
    supports_recipe_writes=False,
    supports_stats=True,
    supports_factory_reset=True,
    supports_brew_overrides=True,
    my_coffee_slots=4,
    strength_levels=3,
    has_aroma_balance=True,
    brew_command_mode=0x0B,
    # UI Contract §6.2.6: process start codes unverified (issue #36).
    verified_maintenance_processes=(),
    recipes=RECIPES_700,
    settings=SETTINGS_700,
    stats=STATS_700,
)

CAPABILITIES_79X = MachineCapabilities(
    unsupported_generic_setting_ids=UNSUPPORTED_GENERIC_SETTINGS,
    family_key="79x",
    model_name="Nivona NICR 79x",
    supports_recipe_writes=False,
    supports_stats=True,
    supports_factory_reset=True,
    supports_brew_overrides=True,
    my_coffee_slots=4,
    strength_levels=5,
    has_aroma_balance=True,
    brew_command_mode=0x0B,
    # UI Contract §6.2.6: process start codes unverified (issue #36).
    verified_maintenance_processes=(),
    recipes=RECIPES_79X,
    settings=SETTINGS_79X,
    stats=STATS_79X,
)


EXPORTS: dict[str, dict] = {
    "700": {
        "recipes": RECIPES_700,
        "settings": SETTINGS_700,
        "stats": STATS_700,
        "standard_layout": STANDARD_LAYOUT_700,
        "mycoffee_layout": MYCOFFEE_LAYOUT_700,
        "capabilities": CAPABILITIES_700,
    },
    "79x": {
        "recipes": RECIPES_79X,
        "settings": SETTINGS_79X,
        "stats": STATS_79X,
        "standard_layout": STANDARD_LAYOUT_79X,
        "mycoffee_layout": MYCOFFEE_LAYOUT_79X,
        "capabilities": CAPABILITIES_79X,
    },
}
