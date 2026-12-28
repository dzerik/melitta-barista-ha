"""Validate and compile the bundled command and register tables once at import."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field
import yaml

from .coffee_platform.domain import SettingDescriptor, StatDescriptor

_RegisterId = Annotated[int, Field(ge=0, le=32767)]
_Code = Annotated[int, Field(ge=-(2**31), lt=2**31)]
_Size = Annotated[int, Field(ge=0, le=255)]


class _Loader(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
    """Safe YAML loader rejecting duplicate keys, including numeric aliases."""

    def construct_mapping(self, node, deep=False):
        """Check duplicate keys before returning a parsed mapping."""
        mapping = super().construct_mapping(node, deep=deep)
        if len(node.value) != len(mapping):
            raise ValueError(f"Duplicate catalog key near line {node.start_mark.line + 1}")
        return mapping


class _Row(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class _Command(_Row):
    tx: _Size | None = None
    rx: _Size | None = None
    encrypted: bool = True
    request: list[Literal["register", "value"]] | None = None


class _Control(_Row):
    setting: str
    name: str
    control: Literal["number", "switch", "select"]
    group: Literal["brew", "water", "power", "system"]
    icon: str
    ts_only: bool = False
    options: str | None = None
    levels: str | None = None
    min: int | None = None
    max: int | None = None
    step: Literal[1] | None = None
    display: Literal["slider", "box"] | None = None


class _Timer(_Row):
    build: int
    code: int
    label: str


class _Melitta(_Row):
    settings: dict[_RegisterId, _Control]
    timer_variants: dict[_RegisterId, _Timer]
    counter_base: _RegisterId
    total_cups: _RegisterId
    cups: dict[_RegisterId, str]


class _Setting(_Row):
    key: str
    title: str
    access: Literal["rw", "ro"]
    options: str | None = None
    is_verified: bool = True


class _Stat(_Row):
    key: str
    title: str
    unit: str | None = None
    is_diagnostic: bool = True
    value_mask: Annotated[int, Field(gt=0, le=0xFFFFFFFF)] | None = None
    entity_key: str | None = None


class _StatLabel(_Row):
    key: str
    title: str


class _Family(_Row):
    settings: dict[_RegisterId, _Setting]
    statistics: list[str]
    extra_statistics: dict[str, str] = Field(default_factory=dict)
    statistic_labels: dict[str, dict[_RegisterId, _StatLabel]] = Field(default_factory=dict)
    exclude_settings: dict[str, list[_RegisterId]] = Field(default_factory=dict)


class _Nivona(_Row):
    statistics: dict[str, dict[_RegisterId, _Stat]]
    families: dict[str, _Family]


class _Catalog(_Row):
    version: Literal[1]
    commands: dict[Annotated[str, Field(pattern="^(H[A-Z]|A|N)$")], _Command]
    options: dict[str, Annotated[dict[_Code, str], Field(min_length=1)]]
    melitta: _Melitta
    nivona: _Nivona

    def choices(self, name: str | None) -> tuple[tuple[int, str], ...]:
        """Resolve an ordered option set, preserving sparse wire codes."""
        if name is None:
            return ()
        if name not in self.options:
            raise ValueError(f"Unknown option set {name}")
        return tuple(self.options[name].items())

    def validate_references(self) -> None:
        """Reject conflicts and incomplete domains before exposing any controls."""
        # The typed numerical codec fixes the only two manual request shapes.
        requests = {k: (v.tx, v.request) for k, v in self.commands.items() if v.request is not None}
        if requests != {"HR": (2, ["register"]), "HW": (6, ["register", "value"])}:
            raise ValueError("Invalid manual request layout")
        if self.commands["HR"].rx != 6 or self.commands["HW"].rx is not None:
            raise ValueError("Invalid numerical response length")
        for opcode, cmd in self.commands.items():
            if cmd.tx is None and cmd.rx is None:
                raise ValueError(f"Missing payload size for {opcode}")
            if cmd.encrypted != (opcode not in ("A", "N")):
                raise ValueError(f"Invalid frame protection for {opcode}")
        if not {"A", "N", "HX"} <= self.commands.keys():
            raise ValueError("Missing status or acknowledgement frames")
        if self.commands["HX"].rx != 8 or self.commands["HX"].tx != 0:
            raise ValueError("Invalid status frame size")
        for ack in ("A", "N"):
            if self.commands[ack].rx != 0 or self.commands[ack].tx is not None:
                raise ValueError("Invalid acknowledgement size")
        mel = self.melitta
        occupied = set(mel.settings) | {mel.total_cups}
        if mel.total_cups in mel.settings or any(
            mel.counter_base + k in occupied or mel.counter_base + k > 32767 for k in mel.cups
        ):
            raise ValueError("Conflicting Melitta counters")
        for reg, control in mel.settings.items():
            options = self.choices(control.options)
            levels = self.choices(control.levels)
            if control.control == "number":
                if (control.min is None or control.max is None or control.min > control.max
                        or control.step != 1 or not control.display or options):
                    raise ValueError(f"Invalid numerical range for {reg}")
                if levels and (len(levels) != control.max - control.min + 1 or any(
                    k != control.min + i for i, (k, _) in enumerate(levels)
                )):
                    raise ValueError(f"Invalid level codes for {reg}")
            elif not options or levels:
                raise ValueError(f"Invalid option set for {reg}")
        for reg, timer in mel.timer_variants.items():
            row = mel.settings.get(reg)
            if not row or row.control != "select" or self.choices(row.options)[-1][0] != timer.code:
                raise ValueError(f"Invalid firmware variant for {reg}")
        for name, family in self.nivona.families.items():
            for model, excluded in family.exclude_settings.items():
                if not set(excluded) <= family.settings.keys():
                    raise ValueError(f"Unknown excluded setting for {name}/{model}")
            for reg, setting in family.settings.items():
                if reg < 100 or (not setting.is_verified and setting.access == "rw"):
                    raise ValueError(f"Invalid register access for {name}/{reg}")
                if not self.choices(setting.options) and setting.key not in ("auto_on_hours", "auto_on_minutes"):
                    raise ValueError(f"Missing options for {name}/{reg}")
            for extra in (None, *family.extra_statistics.values()):
                seen = set(family.settings)
                for group in family.statistics + ([extra] if extra is not None else []):
                    stats = self.nivona.statistics.get(group)
                    if not stats or seen.intersection(stats):
                        raise ValueError(f"Missing or conflicting statistics for {name}/{group}")
                    seen.update(stats)
            for model, labels in family.statistic_labels.items():
                groups = list(family.statistics)
                if model in family.extra_statistics:
                    groups.append(family.extra_statistics[model])
                registers = {reg for group in groups for reg in self.nivona.statistics[group]}
                if not set(labels) <= registers:
                    raise ValueError(f"Unknown statistic label target for {name}/{model}")


def _load(text: str) -> _Catalog:
    loader = _Loader(text)
    try:
        document = _Catalog.model_validate(loader.get_single_data())
    finally:
        loader.dispose()
    document.validate_references()
    return document


CATALOG = _load(Path(__file__).with_suffix(".yaml").read_text(encoding="utf-8"))


def nivona_registers(family: str, model: str | None = None) -> tuple[
    tuple[SettingDescriptor, ...], tuple[StatDescriptor, ...]
]:
    """Build the platform descriptors shared by entities, the contract and debug tools."""
    profile = CATALOG.nivona.families[family]
    settings = tuple(
        SettingDescriptor(
            reg, row.key, row.title, CATALOG.choices(row.options),
            is_verified=row.is_verified, is_writable=row.access == "rw",
        )
        for reg, row in profile.settings.items()
    )
    groups = list(profile.statistics)
    if model in profile.extra_statistics:
        groups.append(profile.extra_statistics[model])
    labels = profile.statistic_labels.get(model or "", {})

    def descriptor(reg: int, row: _Stat) -> StatDescriptor:
        fields = row.model_dump()
        if label := labels.get(reg):
            fields.update(key=label.key, title=label.title, entity_key=row.entity_key or row.key)
        return StatDescriptor(reg, **fields)

    stats = tuple(
        descriptor(reg, row)
        for group in groups
        for reg, row in CATALOG.nivona.statistics[group].items()
    )
    return settings, stats
