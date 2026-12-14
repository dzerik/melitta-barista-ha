"""Bounded application traces and side-effect-free decoders for Diagnostics."""

from __future__ import annotations

from collections import deque
from functools import lru_cache
import json
import math
import string
import time
from typing import NamedTuple

from .brands import get_profile
from .coffee_platform.domain import MachineCapabilities
from .protocol import KNOWN_COMMANDS
from .const import (
    CUP_COUNTER_BASE_ID,
    CUP_COUNTER_RECIPES,
    MELITTA_SETTING_TABLES,
    MELITTA_TIMER_PRESETS,
    SETTING_LEVEL_TOKENS,
    TOTAL_CUPS_ID,
    FeatureFlags,
    melitta_timer_options,
)

MAX_ROWS = 200
MAX_FRAME = 256
MAX_IMPORT = 256 * 1024
_FORMAT = "ble-debug-trace"
_PROFILES = ("melitta", "nivona")
_NIVONA_MODEL_VARIANTS = ("660", "778", "795")
_PROTECTED = (b"HU", b"HA", b"HB", b"HL")
_CORRELATIONS = ("request", "possible_response", "unsolicited_or_late")


def _parsed_feature(value: bool) -> dict:
    return {"layer": "parsed", "operation": "image_transfer", "value": value, "length": None, "hex": None}


def _variant(caps: MachineCapabilities | None) -> str | None:
    if caps is None:
        return None
    if caps.family_key == "700" and 642 in caps.care_diagnostic_ids:
        return "778"
    if caps.status_profile_key in ("legacy-660", "ef253-795"):
        return caps.status_profile_key[-3:]
    return caps.family_key


def decoder_catalog(profile: str, caps: MachineCapabilities | None) -> dict:
    """Describe the active decoder and the public variants available for offline comparison."""
    variants = {key: sorted(get_profile(key).families) for key in _PROFILES}
    variants["nivona"] = sorted(set(variants["nivona"]).union(_NIVONA_MODEL_VARIANTS))
    return {"profile": profile, "variant": _variant(caps), "decoder_variants": variants}


@lru_cache(maxsize=32)
def _capabilities(profile: str, variant: str | None) -> MachineCapabilities | None:
    if variant is None:
        return None
    brand = get_profile(profile)
    if profile == "nivona" and variant in _NIVONA_MODEL_VARIANTS:
        return brand.capabilities_for_dis_model({"model": f"NICR {variant}"})
    try:
        return brand.capabilities_for(variant)
    except KeyError:
        raise ValueError("Unknown decoder variant") from None


class _Register(NamedTuple):
    title: str
    unit: str | None = None
    mask: int | None = None
    options: tuple[tuple[int, str], ...] = ()
    writable: bool = False


@lru_cache(maxsize=32)
def _registers(profile: str, variant: str | None) -> dict[int, _Register]:
    """Classify public numeric settings and counters using their declared descriptors."""
    caps = _capabilities(profile, variant)
    if profile == "melitta":
        rows = {
            CUP_COUNTER_BASE_ID + key: _Register(name, "count") for key, name in CUP_COUNTER_RECIPES.items()
        }
        rows[TOTAL_CUPS_ID] = _Register("Total cups", "count")
        for row in MELITTA_SETTING_TABLES:
            options = SETTING_LEVEL_TOKENS.get(row["setting"], ())
            if row["id"] in MELITTA_TIMER_PRESETS:
                options = melitta_timer_options(row["id"], None)
            rows[row["id"]] = _Register(row["name"], row.get("unit"), options=options, writable=True)
        return rows
    if caps is None:
        return {}
    rows = {
        s.stat_id: _Register(
            "Unresolved care flag" if s.key == "care_flag_642" else s.title, s.unit, s.value_mask
        )
        for s in caps.stats
    }
    rows.update(
        {
            s.setting_id: _Register(s.title, s.unit, options=s.options, writable=s.is_writable)
            for s in caps.settings
        }
    )
    return rows


def _parse_hex(text: str) -> bytes:
    if not isinstance(text, str) or len(text) > MAX_FRAME * 4:
        raise ValueError("Hex input exceeds the frame limit")
    digits = []
    last = 0
    for pos, char in enumerate(text):
        if char in string.whitespace:
            if len(digits) % 2:
                raise ValueError(f"Incomplete byte at offset {last}")
            continue
        if char not in string.hexdigits:
            raise ValueError(f"Invalid hex at offset {pos}")
        if len(digits) == MAX_FRAME * 2:
            raise ValueError(f"Frame exceeds the limit at offset {pos}")
        digits.append(char)
        last = pos
    if len(digits) % 2:
        raise ValueError(f"Incomplete byte at offset {last}")
    return bytes.fromhex("".join(digits))


def _field(name, kind, offset, raw, value=None, *, interpretation=None, unit=None):
    return {
        "name": name,
        "type": kind,
        "offset": offset,
        "length": len(raw),
        "hex": raw.hex(),
        "value": value,
        "interpretation": interpretation,
        "unit": unit,
    }


def _decode_status(profile, variant, payload):
    """Interpret the two distinct eight-byte HX layouts with the brand's parser."""
    caps = _capabilities(profile, variant)
    status = get_profile(profile).parse_status(
        caps.family_key if caps else None,
        payload,
        status_profile_key=caps.status_profile_key if caps else None,
    )
    layout = [
        ("process", 2, status.process.name if status.process else None),
        ("sub_process", 2, status.sub_process.name if status.sub_process else None),
    ]
    if profile == "melitta":
        layout.extend(
            [("info_messages", 1, status.info_messages.name), ("manipulation", 1, status.manipulation.name)]
        )
    else:
        layout.append(("message", 2, status.message_key))
    layout.append(("progress", 2, status.progress))
    offset = 0
    fields = []
    for name, length, meaning in layout:
        raw = payload[offset : offset + length]
        if len(raw) != length:
            if raw:
                fields.append(_field(name, "fragment", offset + 2, raw))
            break
        unit = None
        interpreted_unit = None
        if name == "progress" and status.maintenance_raw_progress_max == 1000:
            unit, interpreted_unit = "‰", "%"
        elif name == "progress" and profile == "melitta":
            unit = "%"
        fields.append(
            _field(
                name,
                "int16" if length == 2 else "uint8",
                offset + 2,
                raw,
                int.from_bytes(raw, "big", signed=length == 2),
                interpretation=meaning if len(payload) >= 8 else None,
                unit=unit,
            )
        )
        if interpreted_unit:
            fields[-1]["interpretation_unit"] = interpreted_unit
        offset += length
    return fields


def decode_frame(
    profile: str, layer: str, data: bytes, *, variant: str | None = None, direction: str | None = None
) -> dict:
    """Decode one explicitly selected byte layer without a transport or mutable protocol."""
    if profile not in _PROFILES or layer not in ("transport", "application"):
        raise ValueError("Unknown decoder profile or layer")
    if direction not in (None, "rx", "tx") or (variant is not None and not isinstance(variant, str)):
        raise ValueError("Invalid decoder context")
    if not isinstance(data, bytes) or len(data) > MAX_FRAME:
        raise ValueError("Invalid frame size")
    _capabilities(profile, variant)
    fields = []
    result = {
        "profile": profile,
        "variant": variant,
        "layer": layer,
        "status": "incomplete",
        "fields": fields,
    }
    if not data:
        return result
    if data.startswith(_PROTECTED) or any(data.startswith(b"S" + cmd) for cmd in _PROTECTED):
        result["status"] = "excluded"
        return result
    if layer == "transport":
        if data[0:1] != b"S":
            result["status"] = "unknown"
            fields.append(_field("fragment", "bytes", 0, data))
            return result
        fields.append(_field("start", "ascii", 0, data[:1], "S"))
        if data[1:2] in (b"A", b"N") and len(data) == 4 and data[-1:] == b"E":
            fields.extend(
                [
                    _field("command", "ascii", 1, data[1:2], chr(data[1])),
                    _field("checksum", "uint8", 2, data[2:3], data[2]),
                    _field("end", "ascii", 3, data[3:], "E"),
                ]
            )
            result["status"] = "complete" if data[2] == (~data[1] & 255) else "invalid_checksum"
        elif len(data) >= 3 and data[1:2] == b"H":
            cmd = data[1:3].decode("ascii", errors="replace")
            fields.append(_field("command", "ascii", 1, data[1:3], cmd))
            rx_shape = KNOWN_COMMANDS.get(cmd)
            tx_length = {"HR": 2, "HW": 6, "HX": 0, "HI": 0}.get(cmd)
            lengths = set()
            if direction != "tx" and rx_shape is not None:
                lengths.add(rx_shape[0] + 5)
            if direction != "rx" and tx_length is not None:
                lengths.update((tx_length + 5, tx_length + 7))
            framed = len(data) in lengths and data.endswith(b"E")
            body = data[3:-1] if framed else data[3:]
            if body:
                fields.append(_field("encrypted_body" if lengths else "wire_data", "bytes", 3, body))
            if framed:
                fields.append(_field("end", "ascii", len(data) - 1, data[-1:], "E"))
                result["status"] = "opaque"
            elif not lengths or len(data) >= max(lengths):
                result["status"] = "unknown"
        elif len(data) > 1:
            fields.append(_field("wire_data", "bytes", 1, data[1:]))
            if len(data) >= 5 and data.endswith(b"E"):
                result["status"] = "opaque"
        return result
    cmd = data[:2]
    if cmd not in (b"HR", b"HW", b"HX", b"A", b"N"):
        result["status"] = "incomplete" if data == b"H" else "unknown"
        fields.append(_field("unclassified", "bytes", 0, data))
        return result
    fields.append(_field("command", "ascii", 0, cmd, cmd.decode("ascii")))
    payload = data[len(cmd) :]
    if cmd in (b"A", b"N"):
        result["status"] = "complete"
        return result
    if cmd == b"HX":
        expected = 0 if direction == "tx" else 8
        fields.extend(_decode_status(profile, variant, payload[:expected]))
    else:
        expected = (
            2 if cmd == b"HR" and (direction == "tx" or (direction is None and len(payload) == 2)) else 6
        )
        descriptor = None
        if len(payload) >= 2:
            register = int.from_bytes(payload[:2], "big", signed=True)
            descriptor = _registers(profile, variant).get(register)
            fields.append(
                _field(
                    "register",
                    "int16",
                    2,
                    payload[:2],
                    register,
                    interpretation=descriptor.title if descriptor else None,
                )
            )
        elif payload:
            fields.append(_field("register", "fragment", 2, payload))
        if expected == 6 and len(payload) >= 6:
            raw = int.from_bytes(payload[2:6], "big", signed=True)
            meaning = unit = None
            if descriptor:
                unit = descriptor.unit
                meaning = (
                    raw & descriptor.mask
                    if descriptor.mask is not None
                    else dict(descriptor.options).get(raw)
                )
            fields.append(_field("value", "int32", 4, payload[2:6], raw, interpretation=meaning, unit=unit))
        elif expected == 6 and len(payload) > 2:
            fields.append(_field("value", "fragment", 4, payload[2:]))
    if len(payload) > expected:
        fields.append(_field("trailing", "bytes", 2 + expected, payload[expected:]))
        result["status"] = "unknown"
    elif direction is None and ((cmd == b"HR" and len(payload) == 2) or (cmd == b"HX" and not payload)):
        result["status"] = "ambiguous"
    elif len(payload) == expected:
        result["status"] = "complete"
    return result


def decode_hex(
    profile: str, layer: str, text: str, *, variant: str | None = None, direction: str | None = None
) -> dict:
    """Decode bounded pasted hex and report invalid character offsets."""
    return decode_frame(profile, layer, _parse_hex(text), variant=variant, direction=direction)


def _permitted(profile, variant, direction, cmd, payload):
    if direction == "rx" and cmd in ("A", "N"):
        return not payload
    if cmd == "HX":
        return len(payload) == (0 if direction == "tx" else 8)
    if cmd not in ("HR", "HW") or (cmd == "HW" and direction != "tx"):
        return False
    if len(payload) != (2 if cmd == "HR" and direction == "tx" else 6):
        return False
    descriptor = _registers(profile, variant).get(int.from_bytes(payload[:2], "big"))
    return descriptor is not None and (cmd != "HW" or descriptor.writable)


class TraceBuffer:
    """Session-local ring storing only fixed, classified application bytes."""

    def __init__(self, capacity: int = MAX_ROWS) -> None:
        if not 1 <= capacity <= MAX_ROWS:
            raise ValueError("Invalid trace capacity")
        self._rows: deque[dict] = deque(maxlen=capacity)
        self._seq = 0
        self._dropped = 0
        self._variant: str | None = None

    def configure(self, capabilities: MachineCapabilities | None) -> None:
        """Select public descriptor metadata for subsequent application observations."""
        self._variant = _variant(capabilities)

    def record(self, profile: str, direction: str, command: str, payload: bytes, correlation: str) -> None:
        """Discard private, unknown and wrong-length data before allocating a row."""
        if profile not in _PROFILES or direction not in ("tx", "rx") or correlation not in _CORRELATIONS:
            return
        if command == "HI" and direction == "rx" and len(payload) == 10:
            detail = _parsed_feature(bool(payload[0] & FeatureFlags.IMAGE_TRANSFER))
        elif _permitted(profile, self._variant, direction, command, payload):
            raw = command.encode("ascii") + payload
            detail = {"layer": "application", "operation": command, "length": len(raw), "hex": raw.hex()}
        else:
            return
        self._seq += 1
        if len(self._rows) == self._rows.maxlen:
            self._dropped += 1
        self._rows.append(
            {
                "seq": self._seq,
                "timestamp": time.time(),
                "profile": profile,
                "variant": self._variant,
                "direction": direction,
                "correlation": correlation,
                "status": "submitted" if direction == "tx" else "observed",
                **detail,
            }
        )

    def snapshot(self) -> dict:
        """Return the currently retained timeline, including overflow and layer coverage."""
        return {
            "rows": [row.copy() for row in self._rows],
            "capacity": self._rows.maxlen,
            "dropped": self._dropped,
            "layers": ["application", "parsed"],
        }

    def clear(self) -> None:
        """Forget session data while keeping sequence IDs monotonic for this object."""
        self._rows.clear()
        self._dropped = 0

    def export(self, ids: list[int]) -> dict:
        """Export only selected observations and reject selections lost to overflow."""
        if not isinstance(ids, list) or len(ids) > MAX_ROWS or any(type(i) is not int for i in ids):
            raise ValueError("Invalid trace selection")
        wanted = set(ids)
        rows = [r.copy() for r in self._rows if r["seq"] in wanted]
        if len(rows) != len(wanted):
            raise ValueError("Selected trace row is no longer available")
        return {"format": _FORMAT, "version": 1, "rows": rows}


def import_trace(text: str) -> dict:
    """Read a bounded v1 export into an offline view, rebuilding every returned row."""
    if not isinstance(text, str) or len(text) > MAX_IMPORT or len(text.encode("utf-8")) > MAX_IMPORT:
        raise ValueError("Trace exceeds the import limit")
    try:
        document = json.loads(text)
    except RecursionError:
        raise ValueError("Invalid trace nesting") from None
    if (
        not isinstance(document, dict)
        or document.get("format") != _FORMAT
        or type(document.get("version")) is not int
        or document["version"] != 1
    ):
        raise ValueError("Unsupported trace format or version")
    source = document.get("rows")
    if not isinstance(source, list) or len(source) > MAX_ROWS:
        raise ValueError("Invalid trace row count")
    rows = []
    previous = 0
    for i, row in enumerate(source):
        if not isinstance(row, dict):
            raise ValueError(f"Invalid trace row {i}")
        profile, variant, direction = row.get("profile"), row.get("variant"), row.get("direction")
        seq, timestamp, correlation = row.get("seq"), row.get("timestamp"), row.get("correlation")
        if (
            type(seq) is not int
            or not previous < seq <= 2**53 - 1
            or type(timestamp) not in (int, float)
            or not 0 <= timestamp <= 253402300799
            or not math.isfinite(timestamp)
            or profile not in _PROFILES
            or row.get("layer") not in ("application", "parsed")
            or direction not in ("tx", "rx")
            or correlation not in _CORRELATIONS
            or (direction == "tx") != (correlation == "request")
            or (variant is not None and not isinstance(variant, str))
        ):
            raise ValueError(f"Invalid trace metadata in row {i}")
        if row["layer"] == "parsed":
            _capabilities(profile, variant)
            if (
                direction != "rx"
                or row.get("operation") != "image_transfer"
                or type(row.get("value")) is not bool
            ):
                raise ValueError(f"Invalid parsed value in row {i}")
            detail = _parsed_feature(row["value"])
        else:
            raw = _parse_hex(row.get("hex"))
            result = decode_frame(profile, "application", raw, direction=direction, variant=variant)
            cmd = raw[:2].decode("ascii", errors="replace")
            if not _permitted(profile, variant, direction, cmd, raw[len(cmd) :]):
                raise ValueError(f"Unclassified trace row {i}")
            detail = {
                "layer": "application",
                "operation": cmd,
                "length": len(raw),
                "hex": raw.hex(),
                "decoded": result,
            }
        rows.append(
            {
                "seq": seq,
                "timestamp": timestamp,
                "profile": profile,
                "variant": variant,
                "direction": direction,
                "correlation": correlation,
                "status": "submitted" if direction == "tx" else "observed",
                **detail,
            }
        )
        previous = seq
    return {"format": _FORMAT, "version": 1, "rows": rows}
