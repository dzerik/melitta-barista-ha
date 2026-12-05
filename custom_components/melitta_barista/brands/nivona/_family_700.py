"""NICR 7xx + 79x families — selectors, settings, stats, layouts, capabilities.

The 700 family and 79x are protocol-siblings: identical recipe-layout,
identical setting register set apart from the 79X drop of off-rinse
(id 103), and the same 105 filter-dependency. Stat tables differ in
recipe-counter labels — 700 has "Creme" (id 201) and a Cappuccino slot;
79X has "Kaffee" and lacks selector 204.

700-proper inherits its setting list from 600 by importing
``_family_600.SETTINGS`` to keep the family relationship explicit.
"""

from __future__ import annotations

from ._family_600 import UNSUPPORTED_GENERIC_SETTINGS

from ..base import (
    MachineCapabilities,
    RecipeDescriptor,
    RecipeFieldLayout,
    SettingDescriptor,
    StatDescriptor,
)
from . import _family_600
from ._stats_helpers import _count, _flag, _pct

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


# 700-proper: identical to 600 settings.
SETTINGS_700: tuple[SettingDescriptor, ...] = _family_600.SETTINGS

# 79X: drops id 103 (off-rinse not exposed on 79X hardware).
SETTINGS_79X: tuple[SettingDescriptor, ...] = tuple(
    s for s in SETTINGS_700 if s.setting_id != 103
)


# 700 family — recipe counters 200..208 plus the 209-221 cumulative block
# shared with the 900 family. These were dropped once because their values
# came back scrambled, but that turned out to be a session leak (several
# clients sharing one notification channel paired responses with the wrong
# requests, fixed in 0.93.0), not absent hardware: on a NICR 779 the
# registers read back distinct, self-consistent and growing with use (#43).
# A family that really lacks one leaves that sensor unavailable, which is
# the honest outcome. Maintenance gauges universal; 105 is the filter
# dependency.
STATS_700: tuple[StatDescriptor, ...] = (
    _count(200, "espresso", "Espresso"),
    _count(201, "cream", "Cream"),                          # "Creme" (700-proper)
    _count(202, "lungo", "Lungo"),
    _count(203, "americano", "Americano"),
    _count(204, "cappuccino", "Cappuccino"),
    _count(205, "latte_macchiato", "Latte macchiato"),
    _count(206, "milk", "Milk"),
    _count(207, "hot_water", "Hot water"),
    _count(208, "my_coffee", "My coffee"),
    _count(209, "steam_drinks", "Steam drinks"),
    _count(210, "powder_coffee", "Powder coffee"),
    _count(211, "single_cup", "Single cup brews"),
    _count(212, "double_cup", "Double cup brews"),
    _count(213, "total_beverages", "Total beverages"),
    _count(214, "clean_coffee_system", "Clean coffee system", "maintenance"),
    _count(215, "clean_frother", "Clean frother", "maintenance"),
    _count(216, "rinse_cycles", "Rinse cycles", "maintenance"),
    _count(217, "rinse_frother", "Rinse frother", "maintenance"),
    _count(218, "rinse_filter", "Rinse filter", "maintenance"),
    _count(219, "filter_changes", "Filter changes", "maintenance"),
    _count(220, "descaling", "Descaling", "maintenance"),
    _count(221, "beverages_via_app", "Beverages via app", "maintenance"),
    _pct(600, "descale_percent", "Descaling progress"),
    _flag(601, "descale_warning", "Descaling warning"),
    _pct(610, "brew_unit_clean_percent", "Brewing unit cleaning progress"),
    _flag(611, "brew_unit_clean_warning", "Brewing unit cleaning warning"),
    _pct(620, "frother_clean_percent", "Frother cleaning progress"),
    _flag(621, "frother_clean_warning", "Frother cleaning warning"),
    _pct(640, "filter_percent", "Filter progress"),
    _flag(641, "filter_warning", "Filter warning"),
    _flag(105, "filter_dependency", "Filter dependency"),
)

# The two filter-related flags on NICR 778 need independent field observations.
STATS_778 = STATS_700 + (
    _flag(630, "frother_rinse_warning", "Frother rinse required"),
    _flag(642, "care_flag_642", "Care flag 642"),
)

# 79X recipe stats follow the 79X selector table (202 Americano, 203
# Cappuccino, no 204). Six counters pack their count into the low word;
# the high word contains a related usage/aggregate value, not more count bits.
STATS_79X: tuple[StatDescriptor, ...] = (
    _count(200, "espresso", "Espresso"),
    _count(201, "coffee", "Coffee"),                        # "Kaffee" on 79X
    _count(202, "americano", "Americano", entity_key="lungo"),
    _count(203, "cappuccino", "Cappuccino", entity_key="americano"),
    # selector 204 absent on 79X hardware
    _count(205, "latte_macchiato", "Latte macchiato"),
    _count(206, "milk", "Milk"),
    _count(207, "hot_water", "Hot water"),
    _count(208, "my_coffee", "My coffee"),
    _count(209, "steam_drinks", "Steam drinks", value_mask=0xFFFF),
    _count(210, "powder_coffee", "Powder coffee", value_mask=0xFFFF),
    _count(211, "single_coffee_brews", "Single coffee brews", entity_key="single_cup"),
    _count(212, "double_cup", "Double cup brews"),
    _count(213, "total_coffee_brews", "Total coffee brews", entity_key="total_beverages"),
    _count(214, "clean_coffee_system", "Clean coffee system", "maintenance", value_mask=0xFFFF),
    _count(215, "clean_frother", "Clean frother", "maintenance", value_mask=0xFFFF),
    _count(216, "rinse_cycles", "Rinse cycles", "maintenance"),
    _count(217, "rinse_frother", "Rinse frother", "maintenance"),
    _count(218, "rinse_filter", "Rinse filter", "maintenance"),
    _count(219, "filter_changes", "Filter changes", "maintenance", value_mask=0xFFFF),
    _count(220, "descaling", "Descaling", "maintenance", value_mask=0xFFFF),
    _count(221, "beverages_via_app", "Beverages via app", "maintenance"),
    # These registers report raw usage, not percentages (values can exceed
    # 100). Keep their released keys; do not invent a scaling denominator.
    StatDescriptor(600, "descale_percent", "Descaling progress"),
    _flag(601, "descale_warning", "Descaling warning"),
    StatDescriptor(610, "brew_unit_clean_percent", "Brewing unit cleaning progress"),
    _flag(611, "brew_unit_clean_warning", "Brewing unit cleaning warning"),
    StatDescriptor(620, "frother_clean_percent", "Frother cleaning progress"),
    _flag(621, "frother_clean_warning", "Frother cleaning warning"),
    StatDescriptor(640, "filter_percent", "Filter progress"),
    _flag(641, "filter_warning", "Filter warning"),
    _flag(105, "filter_dependency", "Filter dependency"),
)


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
