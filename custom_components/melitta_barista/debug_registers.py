"""Model-aware interpretation shared by the debugger and passive frame decoding."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from .brands.nivona._options import nivona_number_range
from .coffee_platform.domain import BrandProfile, MachineCapabilities
from .const import (
    MELITTA_SETTING_TABLES,
    MELITTA_TIMER_PRESETS,
    SETTING_LEVEL_TOKENS,
    MachineType,
    melitta_timer_options,
)
from .protocol_catalog import CATALOG


@dataclass(frozen=True)
class Register:
    """One typed numerical register, including its allowed operations."""

    register: int
    key: str
    title: str
    read: str
    writable: bool = False
    unit: str | None = None
    options: tuple[tuple[int, str], ...] = ()
    minimum: int | None = None
    maximum: int | None = None
    mask: int | None = None

    @property
    def field(self) -> str:
        """Return the stable debugger field identifier."""
        prefix = "statistic" if self.read == "read_statistic" else "setting"
        return f"{prefix}:{self.register}"

    def describe(self) -> dict:
        """Serialize public choices and bounds for the frame builder."""
        return {
            "field": self.field,
            "register": self.register,
            "key": self.key,
            "title": self.title,
            "operations": [self.read, "write_setting"]
            if self.writable
            else [self.read],
            "type": "integer",
            "unit": self.unit,
            "min": self.minimum,
            "max": self.maximum,
            "options": [
                {"value": code, "label": label} for code, label in self.options
            ],
        }

    def interpret(self, raw: int) -> int | str:
        """Decode a register value, retaining unknown numeric values."""
        if self.mask is not None:
            return raw & self.mask
        return dict(self.options).get(raw, raw)


def registers(
    brand: BrandProfile, caps: MachineCapabilities | None, firmware: str | None,
    machine_type: MachineType | None = None,
) -> Iterator[Register]:
    """Resolve the same verified model-specific controls for HR, HW and traces."""
    if caps is None:
        return
    for stat in caps.stats:
        title = "Unresolved care flag" if stat.key == "care_flag_642" else stat.title
        yield Register(
            stat.stat_id,
            stat.key,
            title,
            "read_statistic",
            unit=stat.unit,
            mask=stat.value_mask,
        )
    if brand.brand_slug == "melitta":
        for row in MELITTA_SETTING_TABLES:
            register = int(row["id"])
            if register in caps.unsupported_generic_setting_ids:
                continue
            if row["ts_only"] and (
                caps.family_key != "barista_ts"
                or machine_type == MachineType.BARISTA_T
            ):
                continue
            options = SETTING_LEVEL_TOKENS.get(row["setting"], ())
            if register in MELITTA_TIMER_PRESETS:
                options = melitta_timer_options(register, firmware)
            elif row["control"] == "switch":
                options = CATALOG.choices(CATALOG.melitta.settings[register].options)
            yield Register(
                register,
                row["setting"],
                row["name"],
                "read_setting",
                True,
                row.get("unit"),
                options,
                row.get("min"),
                row.get("max"),
            )
    else:
        for setting in caps.settings:
            if not setting.is_verified or not brand.can_read_setting(
                caps, setting.setting_id
            ):
                continue
            minimum, maximum, unit = (
                (None, None, None) if setting.options else nivona_number_range(setting)
            )
            yield Register(
                setting.setting_id,
                setting.key,
                setting.title,
                "read_setting",
                setting.is_writable,
                setting.unit or unit,
                setting.options,
                minimum,
                maximum,
            )
