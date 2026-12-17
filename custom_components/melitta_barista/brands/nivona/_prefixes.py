"""Serial-prefix tables for Nivona family / model resolution.

Two layers:

- ``_PREFIX_TO_FAMILY`` — exhaustive 3- or 4-char serial prefix to
  family key (``"600"``, ``"700"``, …). Consumed by
  ``NivonaProfile.detect_family``.
- ``_MODEL_OVERRIDES`` — per-prefix surgical patches on top of the
  family default (currently ``my_coffee_slots`` and ``strength_levels``;
  newer hardware regularly differs from the family baseline in those
  two fields).
- ``_MODEL_SETTINGS_EXCLUDE`` — per-prefix HW setting IDs to drop. The
  only entry today is NICR758 missing the aroma-balance profile (id 106).

A 4-char prefix match wins over a 3-char one (``NIVO 8xxx`` serials
share the leading digits with ``NICR 8xxx``-class hypothetical models).
"""

from __future__ import annotations

from ._family_700 import STATS_778
from ._options import _PROFILE_STANDARD_OPTIONS

# Exact model identities that provide incoming status only.
_READ_ONLY_STATUS_PROFILES = {
    "8112": "ef1040",
    "8111": "ef1040-nitro", "8113": "ef1040-nitro",
    "8115": "ef1040-nitro", "8117": "ef1040-nitro",
    "8141": "ef1187",
}

# Per-model overrides applied on top of the family default.
# Key: 3- or 4-char serial prefix; value: ``{field: override_value}``.
_MODEL_OVERRIDES: dict[str, dict] = {
    # 4-char NIVO 8xxx
    "8101": {"my_coffee_slots": 9, "strength_levels": 5},
    "8103": {"my_coffee_slots": 9, "strength_levels": 5},
    "8107": {"my_coffee_slots": 9, "strength_levels": 5},
    # NICR 600 — all 5 strength levels; MyCoffee slot count varies.
    "660": {
        "my_coffee_slots": 1, "strength_levels": 5, "status_profile_key": "legacy-660",
    },
    "670": {"my_coffee_slots": 5, "strength_levels": 5},
    "675": {"my_coffee_slots": 5, "strength_levels": 5},
    "680": {"my_coffee_slots": 5, "strength_levels": 5},
    # NICR 700 (single-slot variants, 3 strength levels)
    "756": {"my_coffee_slots": 1, "strength_levels": 3},
    "758": {"my_coffee_slots": 1, "strength_levels": 3},
    "759": {"my_coffee_slots": 1, "strength_levels": 3},
    # NICR 700 late revisions — single MyCoffee slot but full
    # 5-band strength range (hardware parity with 788/789 and up).
    "768": {"my_coffee_slots": 1, "strength_levels": 5},
    "769": {"my_coffee_slots": 1, "strength_levels": 5},
    "778": {
        "my_coffee_slots": 1, "strength_levels": 5, "stats": STATS_778,
        "care_diagnostic_ids": (105, 215, 217, 620, 621, 630, 640, 641, 642),
    },
    "779": {"my_coffee_slots": 1, "strength_levels": 5},
    # NICR 700 (five-slot variants)
    "788": {"my_coffee_slots": 5, "strength_levels": 5},
    "789": {"my_coffee_slots": 5, "strength_levels": 5},
    # NICR 79x
    "790": {"my_coffee_slots": 5, "strength_levels": 5},
    "791": {"my_coffee_slots": 5, "strength_levels": 5},
    "792": {"my_coffee_slots": 5, "strength_levels": 5},
    "793": {"my_coffee_slots": 5, "strength_levels": 5},
    "794": {"my_coffee_slots": 5, "strength_levels": 5},
    "795": {
        "my_coffee_slots": 5, "strength_levels": 5, "status_profile_key": "ef253-795",
        "unsupported_firmware_stats": (("0253C021B15", 217), ("0253C021B15", 218)),
        "unsupported_identity_probe_firmware": ("0253C021B15",),
        "unsupported_firmware_setting_reads": tuple(
            ("0253C021B15", register) for register in (11, 16, 18, 20, 22, 91)
        ),
    },
    "796": {"my_coffee_slots": 5, "strength_levels": 5},
    "797": {"my_coffee_slots": 5, "strength_levels": 5},
    "799": {"my_coffee_slots": 5, "strength_levels": 5},
    # NICR 900 / 900-light
    "920": {"my_coffee_slots": 9, "strength_levels": 5},
    "930": {"my_coffee_slots": 9, "strength_levels": 5},
    "960": {
        "my_coffee_slots": 9, "strength_levels": 5,
        "brew_profile_options": _PROFILE_STANDARD_OPTIONS[:3],
        "mycoffee_enabled_values": (1, 2), "mycoffee_named_slot_flag": 2,
    },
    "965": {"my_coffee_slots": 9, "strength_levels": 5},
    "970": {
        "my_coffee_slots": 9, "strength_levels": 5,
        "mycoffee_enabled_values": (1, 2), "mycoffee_named_slot_flag": 2,
    },
    # NICR 1030 / 1040
    "030": {"my_coffee_slots": 18, "strength_levels": 5},
    "040": {"my_coffee_slots": 18, "strength_levels": 5},
}


# Per-model settings overrides applied on top of the family table.
# Currently the only surgical filter is dropping ``profile`` (id 106)
# for NICR758 — that specific model omits the aroma-balance profile
# feature, so reading id 106 would NACK/timeout on real hardware.
_MODEL_SETTINGS_EXCLUDE: dict[str, frozenset[int]] = {
    "758": frozenset({106}),
}


# Serial-prefix → family. Exhaustive 4-char then 3-char cascade.
_PREFIX_TO_FAMILY: dict[str, str] = {
    # 4-char (NIVO 8xxx serials). Only 8101 / 8103 / 8107 are confirmed
    # model codes in the 8000 family. Newer 81xx variants reported in
    # the field (#15) fall through to "unknown family"; we'd rather
    # surface that honestly than guess at capability layouts.
    "8101": "8000", "8103": "8000", "8107": "8000",
    # NIVO 9101 has an independent Ef1109 contract.
    "9101": "9101",
    # 3-char (NICR series; matched after 4-char miss)
    "660": "600", "670": "600", "675": "600", "680": "600",
    "756": "700", "758": "700", "759": "700",
    "768": "700", "769": "700", "778": "700", "779": "700",
    "788": "700", "789": "700",
    "790": "79x", "791": "79x", "792": "79x", "793": "79x",
    "794": "79x", "795": "79x", "796": "79x", "797": "79x", "799": "79x",
    "920": "900", "930": "900",
    "960": "900-light", "965": "900-light", "970": "900-light",
    "030": "1030",
    "040": "1040",
}
