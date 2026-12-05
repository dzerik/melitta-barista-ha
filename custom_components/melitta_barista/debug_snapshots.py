"""Sample explicitly selected debugger fields and preserve provenance on failure."""

from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from typing import Any

from homeassistant.core import HomeAssistant, State

from homeassistant.helpers import entity_registry as er

from .coffee_platform.contract import CoffeeMachineClient
from .const import DOMAIN
from .debug_operations import DebugOperations


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _cached_stat(hass: HomeAssistant, client: CoffeeMachineClient, field: str) -> State | None:
    """Look up a published statistic by registry identity, including renamed entities."""
    for desc in client.capabilities.stats:
        if field != f"statistic:{desc.stat_id}":
            continue
        uid = f"{client.address}_stat_{desc.entity_key or desc.key}"
        entity_id = er.async_get(hass).async_get_entity_id("sensor", DOMAIN, uid)
        state = hass.states.get(entity_id) if entity_id else None
        if (state and state.state.isascii() and state.state.isdecimal()
                and len(state.state) <= 10 and int(state.state) <= 0xFFFFFFFF):
            return state
        break
    return None


async def capture_snapshot(
    hass: HomeAssistant, client: CoffeeMachineClient, fields: Sequence[str], *,
    guard: Callable[[], None], operations: DebugOperations,
) -> dict[str, Any]:
    """Read selected fields in order, preserving successful zeros and partial failures."""
    if not fields or len(fields) > 32 or len(set(fields)) != len(fields):
        raise ValueError("invalid_fields")
    guard()
    catalog = {row["field"]: row for row in operations.catalog()["fields"]}
    if any(field not in catalog for field in fields):
        raise ValueError("unsupported_field")
    samples = []
    result = {
        "started_at": _now(), "model": client.model_name,
        "firmware": client.firmware_version, "samples": samples,
    }
    original_caps = client.capabilities
    link_lost = False
    for field in fields:
        guard()
        entry = catalog[field]
        try:
            if link_lost or not client.connected:
                link_lost = True
                reading = {"status": "disconnected"}
            else:
                reading = await operations.read(field)
            status = reading["status"]
        except (TimeoutError, OSError) as exc:
            status = "timeout" if isinstance(exc, TimeoutError) else "no_response"
            reading = {}
        except ValueError as exc:
            # Authorization, stale sessions and model changes still abort the operation.
            status = str(exc)
            if status == "stale_session" and not client.connected:
                status = "disconnected"
                link_lost = True
            if status not in {"busy", "disconnected", "not_ready", "unavailable"}:
                raise
            reading = {}
        guard()
        sample = {
            "field": field, "label": entry["title"], "unit": entry.get("unit"),
            "at": _now(), "raw": reading.get("raw"), "value": reading.get("value"),
            "source": "ble" if status == "read" else "missing", "status": status,
        }
        if sample["source"] == "missing" and client.capabilities is original_caps and original_caps is not None:
            cached = _cached_stat(hass, client, field)
            if cached is not None:
                # A published HA value may have masks applied. No wire value can be inferred.
                sample.update(
                    value=cached.state, source="ha", at=cached.last_updated.isoformat(),
                    age_seconds=max(0, int((datetime.now(timezone.utc) - cached.last_updated).total_seconds())),
                )
        samples.append(sample)
    result["finished_at"] = _now()
    return result
