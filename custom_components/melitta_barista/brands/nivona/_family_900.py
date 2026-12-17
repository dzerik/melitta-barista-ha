"""NICR 9xx + 9xx-light families — selectors, settings, stats, layouts, capabilities.

900 / 900-light are sibling families. Physical 960/965/970 (900-light)
add tank-lighting and touch-lock controls; 920/930 use a minimal table. Both
share recipes and the maintenance stat block. Quantities on 960/965/970
(900-light) use tenths of a milliliter; 920/930 retain their existing scale.

NICR 930 leaves MOVE_CUP_TO_FROTHER (Manipulation 11) set after a brew
until the next status frame; both variants tolerate it so subsequent
brews aren't falsely blocked.
"""

from __future__ import annotations

from ..base import (
    MachineCapabilities,
    RecipeDescriptor,
    RecipeFieldLayout,
)
from ._family_600 import UNSUPPORTED_GENERIC_SETTINGS
from ...protocol_catalog import nivona_registers

RECIPES_900: tuple[RecipeDescriptor, ...] = (
    RecipeDescriptor(0, "Espresso", "espresso", name_key="espresso"),
    RecipeDescriptor(1, "Coffee", "coffee", name_key="coffee"),
    RecipeDescriptor(2, "Americano", "americano", name_key="americano"),
    RecipeDescriptor(3, "Cappuccino", "cappuccino", name_key="cappuccino"),
    RecipeDescriptor(4, "Caffè Latte", "milk_drink", name_key="caffe_latte"),
    RecipeDescriptor(5, "Latte Macchiato", "milk_drink", name_key="latte_macchiato"),
    RecipeDescriptor(6, "Hot Milk", "milk_drink", name_key="hot_milk"),
    RecipeDescriptor(7, "Hot Water", "water", name_key="hot_water"),
)

# 900-light family reuses the 900 recipe table.
RECIPES_900_LIGHT: tuple[RecipeDescriptor, ...] = RECIPES_900


SETTINGS_900, STATS_900 = nivona_registers("900")
SETTINGS_900_LIGHT, STATS_900_LIGHT = nivona_registers("900-light")


# Keep 920/930 separate from the 960/965/970 quantity conversion below.
STANDARD_LAYOUT_900 = RecipeFieldLayout(
    family_key="900",
    strength_offset=1, profile_offset=2, preparation_offset=3,
    two_cups_offset=4,
    coffee_temperature_offset=5, water_temperature_offset=6,
    milk_temperature_offset=7, milk_foam_temperature_offset=8,
    coffee_amount_offset=9, water_amount_offset=10,
    milk_amount_offset=11, milk_foam_amount_offset=12,
    overall_temperature_offset=13,
    fluid_write_scale_10=False,
)

STANDARD_LAYOUT_900_LIGHT = RecipeFieldLayout(
    family_key="900-light",
    fluid_write_scale_10=True,
    strength_offset=1, profile_offset=2, preparation_offset=3,
    two_cups_offset=4,
    coffee_temperature_offset=5, water_temperature_offset=6,
    milk_temperature_offset=7, milk_foam_temperature_offset=8,
    coffee_amount_offset=9, water_amount_offset=10,
    milk_amount_offset=11, milk_foam_amount_offset=12,
    overall_temperature_offset=13,
)


MYCOFFEE_LAYOUT_900 = RecipeFieldLayout(
    family_key="900",
    enabled_offset=0, icon_offset=1, name_offset=2, type_offset=3,
    strength_offset=4, profile_offset=5, preparation_offset=6,
    two_cups_offset=7,
    coffee_temperature_offset=8, water_temperature_offset=9,
    milk_temperature_offset=10, milk_foam_temperature_offset=11,
    coffee_amount_offset=12, water_amount_offset=13,
    milk_amount_offset=14, milk_foam_amount_offset=15,
    overall_temperature_offset=16,
    fluid_write_scale_10=False,
)

MYCOFFEE_LAYOUT_900_LIGHT = RecipeFieldLayout(
    family_key="900-light",
    fluid_write_scale_10=True,
    enabled_offset=0, icon_offset=1, name_offset=2, type_offset=3,
    strength_offset=4, profile_offset=5, preparation_offset=6,
    two_cups_offset=7,
    coffee_temperature_offset=8, water_temperature_offset=9,
    milk_temperature_offset=10, milk_foam_temperature_offset=11,
    coffee_amount_offset=12, water_amount_offset=13,
    milk_amount_offset=14, milk_foam_amount_offset=15,
    overall_temperature_offset=16,
)


CAPABILITIES_900 = MachineCapabilities(
    unsupported_generic_setting_ids=UNSUPPORTED_GENERIC_SETTINGS,
    family_key="900",
    model_name="Nivona NICR 9xx",
    supports_recipe_writes=False,
    supports_stats=True,
    supports_factory_reset=True,
    supports_brew_overrides=True,
    my_coffee_slots=4,
    strength_levels=5,
    has_aroma_balance=False,
    brew_command_mode=0x0B,
    fluid_scale_factor=1,
    tolerated_brew_manipulations=(11,),
    # UI Contract §6.2.6: process start codes unverified (issue #36).
    verified_maintenance_processes=(),
    recipes=RECIPES_900,
    settings=SETTINGS_900,
    stats=STATS_900,
)

CAPABILITIES_900_LIGHT = MachineCapabilities(
    fluid_scale_factor=10,
    unsupported_generic_setting_ids=UNSUPPORTED_GENERIC_SETTINGS,
    family_key="900-light",
    model_name="Nivona NICR 9xx Light",
    supports_recipe_writes=False,
    supports_stats=True,
    supports_factory_reset=True,
    supports_brew_overrides=True,
    my_coffee_slots=4,
    first_mycoffee_selector=8,
    strength_levels=3,
    brew_command_mode=0x0B,
    tolerated_brew_manipulations=(11,),
    # UI Contract §6.2.6: process start codes unverified (issue #36).
    verified_maintenance_processes=(),
    recipes=RECIPES_900_LIGHT,
    settings=SETTINGS_900_LIGHT,
    stats=STATS_900_LIGHT,
)


EXPORTS: dict[str, dict] = {
    "900": {
        "recipes": RECIPES_900,
        "settings": SETTINGS_900,
        "stats": STATS_900,
        "standard_layout": STANDARD_LAYOUT_900,
        "mycoffee_layout": MYCOFFEE_LAYOUT_900,
        "capabilities": CAPABILITIES_900,
    },
    "900-light": {
        "recipes": RECIPES_900_LIGHT,
        "settings": SETTINGS_900_LIGHT,
        "stats": STATS_900_LIGHT,
        "standard_layout": STANDARD_LAYOUT_900_LIGHT,
        "mycoffee_layout": MYCOFFEE_LAYOUT_900_LIGHT,
        "capabilities": CAPABILITIES_900_LIGHT,
    },
}
