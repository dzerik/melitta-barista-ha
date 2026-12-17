"""Versioned, data-only Nivona HX profiles shared by the decoder and editor."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re

from jsonschema import Draft202012Validator
import yaml

_FOLDER = Path(__file__).parent
SCHEMA = json.loads((_FOLDER / "status.schema.json").read_text(encoding="utf-8"))
_VALIDATOR = Draft202012Validator(SCHEMA)
MAX_TEXT = 16384
_FORMAT = SCHEMA["properties"]["format"]["const"]


class ProfileError(ValueError):
    """Report a validation error at a one-based YAML source location."""

    def __init__(self, message, mark=None):
        super().__init__(message)
        self.line = mark.line + 1 if mark else 1
        self.column = mark.column + 1 if mark else 1


def _read(text: str):
    """Read only scalar strings and mappings, with unambiguous source marks."""
    marks = {}
    seen = set()

    def visit(node, path):
        if node is None:
            raise ProfileError("Expected a YAML mapping")
        if node in seen or len(path) > 5:
            raise ProfileError("Aliases and deeply nested mappings are unsupported", node.start_mark)
        seen.add(node)
        marks[path] = node.start_mark
        if isinstance(node, yaml.ScalarNode) and node.tag == "tag:yaml.org,2002:str":
            return node.value
        if not isinstance(node, yaml.MappingNode) or node.tag != "tag:yaml.org,2002:map":
            raise ProfileError("Expected a mapping or a scalar", node.start_mark)
        result = {}
        for key, child in node.value:
            if not isinstance(key, yaml.ScalarNode) or key.tag != "tag:yaml.org,2002:str" or key in seen:
                raise ProfileError("Expected a plain key", key.start_mark)
            seen.add(key)
            if key.value in result:
                raise ProfileError(f"Duplicate key {key.value!r}", key.start_mark)
            result[key.value] = visit(child, (*path, key.value))
        return result

    try:
        # BaseLoader preserves numeric prefixes (030, 040) and avoids implicit
        # type conversion. Compose nodes only, without invoking constructors.
        root = yaml.compose(text, Loader=yaml.BaseLoader)
        return visit(root, ()), marks
    except yaml.YAMLError as exc:
        raise ProfileError(getattr(exc, "problem", None) or "Invalid YAML", getattr(exc, "problem_mark", None)) from exc
    except RecursionError as exc:
        raise ProfileError("YAML nesting is too deep") from exc


@dataclass(frozen=True)
class StatusProfile:
    """Integer lookups prepared once per stock profile or validated draft."""

    name: str
    processes: dict[int, str]
    phases: dict[int, str]
    messages: dict[int, str]

    def to_yaml(self) -> str:
        """Serialize known fields in stable order without comments or identifiers."""
        return yaml.safe_dump({
            "format": _FORMAT, "profile": self.name,
            "processes": dict(sorted(self.processes.items())),
            "phases": dict(sorted(self.phases.items())),
            "messages": dict(sorted(self.messages.items())),
        }, sort_keys=False)


def _compile(document, marks, expected: str) -> StatusProfile:
    error = next(_VALIDATOR.iter_errors(document), None)
    if error:
        path = tuple(error.absolute_path)
        if error.validator == "additionalProperties" and not path and isinstance(document, dict):
            extra = next((k for k in document if k not in SCHEMA["properties"]), None)
            if extra is not None:
                path = (extra,)
        if error.validator in ("pattern", "not"):
            path = (*path, error.instance)
        raise ProfileError(error.message[:400], marks.get(path, marks.get(path[:-1])))
    if document["profile"] != expected:
        raise ProfileError(f"Expected profile {expected}", marks.get(("profile",)))
    tables = {}
    for field in ("processes", "phases", "messages"):
        table = {}
        for code, value in document[field].items():
            if not -32768 <= int(code) <= 32767 or str(int(code)) != code:
                raise ProfileError("Expected a signed 16-bit code", marks.get((field, code)))
            table[int(code)] = value
        tables[field] = table
    return StatusProfile(expected, **tables)


def parse_draft(text: str, expected: str) -> StatusProfile:
    """Validate an editable profile against the embedded schema and its binding."""
    if not isinstance(text, str):
        raise ProfileError("Expected YAML text")
    if len(text) > MAX_TEXT:
        raise ProfileError("Profile too large")
    document, marks = _read(text)
    return _compile(document, marks, expected)


def _load():
    catalog, _ = _read((_FOLDER / "status.yaml").read_text(encoding="utf-8"))
    profiles = {
        key: _compile({"format": _FORMAT, "profile": key, **data}, {}, key)
        for key, data in catalog["profiles"].items()
    }
    families = catalog["families"]
    if not set(families.values()) <= profiles.keys():
        raise ValueError("Unknown Nivona family status profile")
    commands, observers, overrides = {}, {}, {}
    for prefix, model in catalog["models"].items():
        family, profile = model.get("family"), model.get("profile")
        if not re.fullmatch(r"[0-9]{3,4}", prefix) or set(model) - {"family", "profile"}:
            raise ValueError(f"Invalid Nivona model {prefix}")
        if profile is not None and profile not in profiles:
            raise ValueError(f"Invalid Nivona status profile for {prefix}")
        if family in families:
            commands[prefix] = family
            if profile:
                overrides[prefix] = profile
        elif family is None and profile and len(prefix) == 4:
            observers[prefix] = profile
        else:
            raise ValueError(f"Invalid Nivona family for {prefix}")
    return profiles, families, commands, observers, overrides


PROFILES, FAMILY_STATUS_PROFILES, MODEL_FAMILIES, OBSERVERS, MODEL_STATUS = _load()
