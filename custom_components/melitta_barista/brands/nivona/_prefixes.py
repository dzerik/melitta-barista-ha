"""Serial-prefix tables for Nivona family / model resolution.

The bundled YAML catalog supplies prefixes and status profile bindings.
Python retains the remaining capability and setting overrides.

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

from ._catalog import MODEL_FAMILIES, MODEL_STATUS, OBSERVERS
from ...coffee_platform.domain import PictureSpec
from ...protocol_catalog import CATALOG, nivona_registers
from ._options import _PROFILE_STANDARD_OPTIONS

_PREFIX_TO_FAMILY = MODEL_FAMILIES
_READ_ONLY_STATUS_PROFILES = OBSERVERS

# Per-model overrides applied on top of the family default.
# Key: 3- or 4-char serial prefix; value: ``{field: override_value}``.
_EF1109_PICTURE = PictureSpec(800, 480, toggle=124)
_EF698_PICTURE = PictureSpec(854, 480, transpose=True)
_LEGACY_PICTURE = PictureSpec(854, 480, transpose=True, require_flag=True, legacy=True)

_MODEL_OVERRIDES: dict[str, dict] = {
    "9101": {"picture": _EF1109_PICTURE},
    "9103": {"picture": _EF1109_PICTURE, "model_name": "Nivona NIVO 9103"},
    # 4-char NIVO 8xxx
    "8101": {"my_coffee_slots": 9, "strength_levels": 5},
    "8103": {"my_coffee_slots": 9, "strength_levels": 5},
    "8107": {"my_coffee_slots": 9, "strength_levels": 5},
    # NICR 600 — all 5 strength levels; MyCoffee slot count varies.
    "660": {
        "my_coffee_slots": 1, "strength_levels": 5,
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
        "my_coffee_slots": 1, "strength_levels": 5,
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
        "my_coffee_slots": 5, "strength_levels": 5,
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
    "920": {"picture": _LEGACY_PICTURE, "my_coffee_slots": 9, "strength_levels": 5},
    "930": {"picture": _LEGACY_PICTURE, "my_coffee_slots": 9, "strength_levels": 5},
    "960": {
        "picture": _EF698_PICTURE,
        "my_coffee_slots": 9, "strength_levels": 5,
        "brew_profile_options": _PROFILE_STANDARD_OPTIONS[:3],
        "mycoffee_enabled_values": (1, 2), "mycoffee_named_slot_flag": 2,
    },
    "965": {"picture": _EF698_PICTURE, "my_coffee_slots": 9, "strength_levels": 5},
    "970": {
        "picture": _EF698_PICTURE,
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
_MODEL_SETTINGS_EXCLUDE: dict[str, frozenset[int]] = {}
for _family, _registers in CATALOG.nivona.families.items():
    _stats_models = _registers.extra_statistics.keys() | _registers.statistic_labels.keys()
    for _prefix in _registers.exclude_settings.keys() | _stats_models:
        if _PREFIX_TO_FAMILY.get(_prefix) != _family:
            raise ValueError(f"Invalid register override for {_family}/{_prefix}")
        if _prefix in _registers.exclude_settings:
            _MODEL_SETTINGS_EXCLUDE[_prefix] = frozenset(_registers.exclude_settings[_prefix])
        if _prefix in _stats_models:
            _MODEL_OVERRIDES.setdefault(_prefix, {})["stats"] = nivona_registers(_family, _prefix)[1]


for _prefix, _profile in MODEL_STATUS.items():
    _MODEL_OVERRIDES.setdefault(_prefix, {})["status_profile_key"] = _profile
