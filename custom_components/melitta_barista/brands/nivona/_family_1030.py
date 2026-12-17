"""NICR 1030 + 1040 families — selectors, settings, stats, layouts, capabilities.

1030 and 1040 are sibling families with the largest setting set
(14 / 17 settings, MyCoffee slots up to 18, full 5-band strength).
1040 is a superset of 1030 — adds milk-foam-temperature (id 117),
power-on-rinse (118), power-on-frother-time (119), and uses
different profile and milk-temperature scales. 1040 omits the hot-milk counter.
"""

from __future__ import annotations

from ..base import (
    MachineCapabilities,
    RecipeDescriptor,
    RecipeFieldLayout,
)
from ._family_600 import UNSUPPORTED_GENERIC_SETTINGS
from ...protocol_catalog import nivona_registers

RECIPES_1030: tuple[RecipeDescriptor, ...] = (
    RecipeDescriptor(0, "Espresso", "espresso", name_key="espresso"),
    RecipeDescriptor(1, "Coffee", "coffee", name_key="coffee"),
    RecipeDescriptor(2, "Americano", "americano", name_key="americano"),
    RecipeDescriptor(3, "Cappuccino", "cappuccino", name_key="cappuccino"),
    RecipeDescriptor(4, "Caffè Latte", "milk_drink", name_key="caffe_latte"),
    RecipeDescriptor(5, "Latte Macchiato", "milk_drink", name_key="latte_macchiato"),
    RecipeDescriptor(6, "Hot Water", "water", name_key="hot_water"),
    RecipeDescriptor(7, "Warm Milk", "milk_drink", name_key="warm_milk"),
    RecipeDescriptor(8, "Hot Milk", "milk_drink", name_key="hot_milk"),
    RecipeDescriptor(9, "Frothy Milk", "milk_drink", name_key="frothy_milk"),
)

RECIPES_1040: tuple[RecipeDescriptor, ...] = (
    RecipeDescriptor(0, "Espresso", "espresso", name_key="espresso"),
    RecipeDescriptor(1, "Coffee", "coffee", name_key="coffee"),
    RecipeDescriptor(2, "Americano", "americano", name_key="americano"),
    RecipeDescriptor(3, "Cappuccino", "cappuccino", name_key="cappuccino"),
    RecipeDescriptor(4, "Caffè Latte", "milk_drink", name_key="caffe_latte"),
    RecipeDescriptor(5, "Latte Macchiato", "milk_drink", name_key="latte_macchiato"),
    RecipeDescriptor(6, "Hot Water", "water", name_key="hot_water"),
    RecipeDescriptor(7, "Warm Milk", "milk_drink", name_key="warm_milk"),
    RecipeDescriptor(8, "Frothy Milk", "milk_drink", name_key="frothy_milk"),
)


SETTINGS_1030, STATS_1030 = nivona_registers("1030")
SETTINGS_1040, STATS_1040 = nivona_registers("1040")


STANDARD_LAYOUT_1030 = RecipeFieldLayout(
    family_key="1030",
    strength_offset=1, profile_offset=2, preparation_offset=3,
    two_cups_offset=4,
    coffee_temperature_offset=5, water_temperature_offset=6,
    milk_temperature_offset=7, milk_foam_temperature_offset=8,
    coffee_amount_offset=9, water_amount_offset=10,
    milk_amount_offset=11, milk_foam_amount_offset=12,
)

STANDARD_LAYOUT_1040 = RecipeFieldLayout(
    family_key="1040",
    strength_offset=1, profile_offset=2, preparation_offset=3,
    two_cups_offset=4,
    coffee_temperature_offset=5, water_temperature_offset=6,
    milk_temperature_offset=7, milk_foam_temperature_offset=8,
    coffee_amount_offset=9, water_amount_offset=10,
    milk_amount_offset=11, milk_foam_amount_offset=12,
)


MYCOFFEE_LAYOUT_1030 = RecipeFieldLayout(
    family_key="1030",
    enabled_offset=0, icon_offset=1, name_offset=2, type_offset=3,
    strength_offset=4, profile_offset=5, preparation_offset=6,
    two_cups_offset=7,
    coffee_temperature_offset=8, water_temperature_offset=9,
    milk_temperature_offset=10, milk_foam_temperature_offset=11,
    coffee_amount_offset=12, water_amount_offset=13,
    milk_amount_offset=14, milk_foam_amount_offset=15,
)

MYCOFFEE_LAYOUT_1040 = RecipeFieldLayout(
    family_key="1040",
    enabled_offset=0, icon_offset=1, name_offset=2, type_offset=3,
    strength_offset=4, profile_offset=5, preparation_offset=6,
    two_cups_offset=7,
    coffee_temperature_offset=8, water_temperature_offset=9,
    milk_temperature_offset=10, milk_foam_temperature_offset=11,
    coffee_amount_offset=12, water_amount_offset=13,
    milk_amount_offset=14, milk_foam_amount_offset=15,
)


CAPABILITIES_1030 = MachineCapabilities(
    unsupported_generic_setting_ids=UNSUPPORTED_GENERIC_SETTINGS,
    family_key="1030",
    model_name="Nivona NICR 1030",
    supports_recipe_writes=False,
    supports_stats=False,
    supports_factory_reset=True,
    supports_brew_overrides=True,
    my_coffee_slots=4,
    first_mycoffee_selector=10,
    strength_levels=5,
    brew_command_mode=0x0B,
    # UI Contract §6.2.6: process start codes unverified (issue #36).
    verified_maintenance_processes=(),
    recipes=RECIPES_1030,
    settings=SETTINGS_1030,
    stats=STATS_1030,
)

CAPABILITIES_1040 = MachineCapabilities(
    unsupported_generic_setting_ids=UNSUPPORTED_GENERIC_SETTINGS,
    family_key="1040",
    model_name="Nivona NICR 1040",
    supports_recipe_writes=False,
    supports_stats=False,
    supports_factory_reset=True,
    supports_brew_overrides=True,
    brew_temperature_max=((8, 1),),
    my_coffee_slots=4,
    first_mycoffee_selector=10,
    strength_levels=5,
    brew_command_mode=0x0B,
    # UI Contract §6.2.6: process start codes unverified (issue #36).
    verified_maintenance_processes=(),
    recipes=RECIPES_1040,
    settings=SETTINGS_1040,
    stats=STATS_1040,
)


EXPORTS: dict[str, dict] = {
    "1030": {
        "recipes": RECIPES_1030,
        "settings": SETTINGS_1030,
        "stats": STATS_1030,
        "standard_layout": STANDARD_LAYOUT_1030,
        "mycoffee_layout": MYCOFFEE_LAYOUT_1030,
        "capabilities": CAPABILITIES_1030,
    },
    "1040": {
        "recipes": RECIPES_1040,
        "settings": SETTINGS_1040,
        "stats": STATS_1040,
        "standard_layout": STANDARD_LAYOUT_1040,
        "mycoffee_layout": MYCOFFEE_LAYOUT_1040,
        "capabilities": CAPABILITIES_1040,
    },
}
