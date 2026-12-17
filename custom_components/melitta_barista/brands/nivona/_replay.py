"""Offline HX comparison. Nothing in this module dispatches live callbacks."""

from __future__ import annotations

from collections import Counter
import difflib
import math
import re
import struct

from ...lifecycle import LifecycleDetector
from ._catalog import StatusProfile
from ._status import parse_status

MAX_FRAMES = 200
_HEX = re.compile(r"[0-9a-fA-F]{16}")


def samples(rows: list[dict]) -> list[dict]:
    """Accept only complete HX fields and replace absolute times with elapsed seconds."""
    if len(rows) > MAX_FRAMES:
        raise ValueError("too_many_frames")
    frames = []
    previous = 0
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid_frame")
        ts = row.get("ts")
        raw = row.get("hex")
        if (
            row.get("cmd") != "HX" or not isinstance(raw, str) or not _HEX.fullmatch(raw)
            or type(ts) not in (int, float) or not 0 <= ts <= 1e11 or not math.isfinite(ts)
        ):
            raise ValueError("invalid_frame")
        if not frames:
            first = ts
        elif ts < previous:
            raise ValueError("invalid_frame_order")
        frames.append({"cmd": "HX", "ts": round(ts - first, 3), "hex": raw.lower()})
        previous = ts
    return frames


def _reading(status):
    return {
        "process": status.process.name if status.process else None,
        "phase": status.sub_process.name if status.sub_process else None,
        "message": status.message_key,
        "action": status.manipulation.name if status.manipulation else None,
        "care": status.maintenance_label,
        "progress": status.progress,
    }


def compare(family: str | None, stock: StatusProfile, draft: StatusProfile, frames: list[dict]) -> dict:
    """Compare two independent lifecycle detectors against the same sanitized samples."""
    detectors = [LifecycleDetector(), LifecycleDetector()]
    totals = [Counter(), Counter()]
    timeline = []
    for frame in frames:
        payload = bytes.fromhex(frame["hex"])
        readings = []
        for i, variant in enumerate((None, draft)):
            status = parse_status(family, payload, status_profile_key=stock.name, draft=variant)
            events = detectors[i].feed(status, now=frame["ts"])
            totals[i].update(event.type for event in events)
            readings.append({**_reading(status), "events": [event.type for event in events]})
        if timeline and timeline[-1]["hex"] == frame["hex"] and not any(r["events"] for r in readings):
            timeline[-1]["count"] += 1
            continue
        timeline.append({
            **frame, "count": 1, "codes": struct.unpack(">hhhh", payload),
            "before": readings[0], "after": readings[1],
        })
    before, after = stock.to_yaml(), draft.to_yaml()
    return {
        "format": "nivona-hx-report-v1", "yaml": after,
        "diff": "".join(difflib.unified_diff(
            before.splitlines(True), after.splitlines(True), fromfile="stock.yaml", tofile="local.yaml",
        )),
        "frames": frames, "timeline": timeline,
        "before": dict(totals[0]), "after": dict(totals[1]),
    }
