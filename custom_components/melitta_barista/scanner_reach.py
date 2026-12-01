"""Which Bluetooth scanners see the machine, and whether any of them can connect.

The integration drives the machine over an active, bonded GATT connection.
Some Home Assistant Bluetooth scanners only forward advertisements — Shelly
and SMLIGHT devices are the common ones — so a machine seen exclusively
through them is visible yet unreachable. Home Assistant's own lookups default
to ``connectable=True`` and hide that situation entirely: the machine simply
never shows up, and pairing fails without saying why. This module surfaces it
for the setup flow and for diagnostics (issue #44).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant

from .coffee_platform.contract import CoffeeMachineClient

_LOGGER = logging.getLogger("melitta_barista")


@dataclass(frozen=True, slots=True)
class ScannerSighting:
    """One scanner that currently holds an advertisement from the machine."""

    source: str
    name: str
    scanner_type: str
    connectable: bool
    rssi: int | None
    observed_at: float | None = None


def observation_timestamp(monotonic_stamp: float | None) -> float | None:
    """Convert HA's original scan time to Unix seconds, including cached packets."""
    if not isinstance(monotonic_stamp, (int, float)) or monotonic_stamp <= 0:
        return None
    return time.time() - max(0.0, time.monotonic() - monotonic_stamp)


def async_scanner_sightings(
    hass: HomeAssistant, address: str,
) -> list[ScannerSighting]:
    """Every scanner — connectable or not — that currently sees ``address``.

    Never raises: the Bluetooth manager may be absent or mid-reload, and both
    callers (a setup form, a diagnostics download) must keep working then.
    """
    try:
        scanner_devices = bluetooth.async_scanner_devices_by_address(
            hass, address, connectable=False,
        )
        # Local Bleak scanners may keep per-device times only in HA's
        # manager history. It advances even for duplicate advertisements.
        history = {}
        for connectable in (True, False):
            info = bluetooth.async_last_service_info(hass, address, connectable=connectable)
            if info is not None and (stamp := observation_timestamp(info.time)) is not None:
                history[info.source] = max(stamp, history.get(info.source, 0.0))
    except Exception:  # noqa: BLE001 — registry probing must never break callers
        _LOGGER.debug("Scanner sighting lookup failed", exc_info=True)
        return []

    sightings: list[ScannerSighting] = []
    for scanner_device in scanner_devices:
        scanner = scanner_device.scanner
        source = str(getattr(scanner, "source", "") or "")
        rssi = getattr(scanner_device.advertisement, "rssi", None)
        timestamps = getattr(scanner, "discovered_device_timestamps", {})
        observed_at = observation_timestamp(timestamps.get(address))
        if source in history:
            observed_at = max(history[source], observed_at or 0.0)
        sightings.append(
            ScannerSighting(
                source=source,
                name=str(getattr(scanner, "name", None) or source),
                scanner_type=type(scanner).__name__,
                connectable=bool(getattr(scanner, "connectable", False)),
                rssi=rssi if isinstance(rssi, int) else None,
                observed_at=observed_at,
            )
        )
    return sightings


def bluetooth_observations(client: CoffeeMachineClient, sightings: list[ScannerSighting]) -> dict[str, Any]:
    """Summarize scanner evidence, the authenticated link and valid status independently."""
    reported = getattr(client, "seen_ble_sources", {})
    observed = reported.copy() if isinstance(reported, dict) else {}
    remember = getattr(client, "record_ble_sighting", None)
    for sighting in sightings:
        if sighting.source and sighting.observed_at is not None:
            if remember is not None:
                remember(sighting.source, sighting.observed_at)
            observed[sighting.source] = max(observed.get(sighting.source, 0), sighting.observed_at)
    latest = max(observed, key=observed.get) if observed else None
    connected = client.connected
    return {
        "connected": connected,
        "active_source": getattr(client, "last_connected_source", None) if connected else None,
        "bound_source": getattr(client, "ble_source_affinity", None),
        "last_advertisement": {"source": latest, "timestamp": observed[latest]} if latest else None,
        "last_valid_status_at": getattr(client, "last_valid_status_at", None),
    }


def advertisement_only_scanner_names(sightings: list[ScannerSighting]) -> list[str]:
    """Names of the scanners seeing the machine when none of them can connect.

    Empty when the machine is not seen at all (off, out of range — the normal
    pairing path reports that) or when at least one connectable scanner sees
    it, since Home Assistant routes connections through that one.
    """
    if not sightings or any(sighting.connectable for sighting in sightings):
        return []
    return sorted({sighting.name for sighting in sightings})
