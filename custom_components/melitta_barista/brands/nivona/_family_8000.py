"""NIVO 8xxx family — selectors, settings, stats, layouts, capabilities.

The 8000 family is the only Nivona family that uses
``brew_command_mode = 0x04`` (every other family uses 0x0B). It also
exposes the smallest setting set (4 entries — no Auto-On pair, no
profile select), but the richest stat block: 8000 firmware tracks
extended counters 211 (grinding count), 212 (reserve count), 602
(descale state machine), 630 (frother-rinse needed) on top of the
universal beverage/maintenance set.

NICR 8107 additionally exposes chilled-brew selectors 8/9/10. Firmware
1040A015G15, 1040A016G16 and 1040A017G17 use their saved recipes (HE byte[5]=0).
Unlisted firmware follows the temporary-recipe path with the required raw
temperature marker 99. Model-specific preparation metadata is applied
by ``NivonaProfile.capabilities_for_model`` for prefix 8107.
"""

from __future__ import annotations

from ..base import (
    MachineCapabilities,
    RecipeDescriptor,
    RecipeFieldLayout,
)
from ._family_600 import UNSUPPORTED_GENERIC_SETTINGS
from ...protocol_catalog import nivona_registers

RECIPES_8000: tuple[RecipeDescriptor, ...] = (
    RecipeDescriptor(0, "Espresso", "espresso", name_key="espresso"),
    RecipeDescriptor(1, "Coffee", "coffee", name_key="coffee"),
    RecipeDescriptor(2, "Americano", "americano", name_key="americano"),
    RecipeDescriptor(3, "Cappuccino", "cappuccino", name_key="cappuccino"),
    RecipeDescriptor(4, "Caffè Latte", "milk_drink", name_key="caffe_latte"),
    RecipeDescriptor(5, "Latte Macchiato", "milk_drink", name_key="latte_macchiato"),
    RecipeDescriptor(6, "Milk", "milk_drink", name_key="milk"),
    RecipeDescriptor(7, "Hot Water", "water", name_key="hot_water"),
)

RECIPES_8000_CHILLED: tuple[RecipeDescriptor, ...] = RECIPES_8000 + (
    RecipeDescriptor(8,  "Chilled Espresso",  "espresso",
                     name_key="chilled_espresso"),
    RecipeDescriptor(9,  "Chilled Lungo",     "coffee",
                     name_key="chilled_lungo"),
    RecipeDescriptor(10, "Chilled Americano", "americano",
                     name_key="chilled_americano"),
)

# Chilled selector numbers in the NICR 8107 catalog.
CHILLED_SELECTORS: frozenset[int] = frozenset({8, 9, 10})


SETTINGS_8000, STATS_8000 = nivona_registers("8000")


STANDARD_LAYOUT_8000 = RecipeFieldLayout(
    family_key="8000",
    strength_offset=1, profile_offset=2, temperature_offset=3,
    two_cups_offset=4, coffee_amount_offset=5, water_amount_offset=6,
    milk_amount_offset=7, milk_foam_amount_offset=8,
)


MYCOFFEE_LAYOUT_8000 = RecipeFieldLayout(
    family_key="8000",
    enabled_offset=0, name_offset=2, icon_offset=3, type_offset=3,
    strength_offset=4, profile_offset=5, temperature_offset=6,
    two_cups_offset=7, coffee_amount_offset=8, water_amount_offset=9,
    milk_amount_offset=10, milk_foam_amount_offset=11,
)


CAPABILITIES_8000 = MachineCapabilities(
    unsupported_generic_setting_ids=UNSUPPORTED_GENERIC_SETTINGS,
    family_key="8000",
    model_name="Nivona NIVO 8xxx",
    supports_recipe_writes=False,
    supports_stats=True,
    # 8000 has no factory-reset HE in vendor app — mirror that gating.
    supports_factory_reset=False,
    supports_brew_overrides=True,
    my_coffee_slots=4,
    strength_levels=5,
    brew_command_mode=0x04,    # NIVO8000 uses different brew opcode byte
    # UI Contract §6.2.6: process start codes unverified (issue #36).
    verified_maintenance_processes=(),
    recipes=RECIPES_8000,
    settings=SETTINGS_8000,
    stats=STATS_8000,
)


EXPORTS: dict[str, dict] = {
    "8000": {
        "recipes": RECIPES_8000,
        "settings": SETTINGS_8000,
        "stats": STATS_8000,
        "standard_layout": STANDARD_LAYOUT_8000,
        "mycoffee_layout": MYCOFFEE_LAYOUT_8000,
        "capabilities": CAPABILITIES_8000,
    },
}
