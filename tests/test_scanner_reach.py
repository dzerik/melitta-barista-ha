"""Tests for scanner reachability: visible-but-unconnectable machines (issue #44)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.core import HomeAssistant

from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.scanner_reach import (
    ScannerSighting,
    advertisement_only_scanner_names,
    async_scanner_sightings,
    bluetooth_observations,
)

from . import MOCK_ADDRESS

_LOOKUP = (
    "custom_components.melitta_barista.scanner_reach.bluetooth."
    "async_scanner_devices_by_address"
)


class ShellyBLEScanner:
    """Stand-in for an advertisement-only remote scanner."""

    def __init__(self, source: str, name: str) -> None:
        self.source = source
        self.name = name
        self.connectable = False


class HaScanner:
    """Stand-in for a connectable scanner (local adapter / ESPHome proxy)."""

    def __init__(self, source: str, name: str) -> None:
        self.source = source
        self.name = name
        self.connectable = True


def _scanner_device(scanner, rssi=-70):
    return SimpleNamespace(
        scanner=scanner, ble_device=object(),
        advertisement=SimpleNamespace(rssi=rssi),
    )


def _sighting(name: str, *, connectable: bool) -> ScannerSighting:
    return ScannerSighting(
        source=name, name=name, scanner_type="X",
        connectable=connectable, rssi=None,
    )


async def test_sightings_include_non_connectable_scanners(
    hass: HomeAssistant,
) -> None:
    """The lookup asks for every scanner, not only the connectable ones."""
    devices = [
        _scanner_device(ShellyBLEScanner("AA:00:00:00:00:01", "shelly-hall"), -60),
        _scanner_device(HaScanner("hci0", "hci0 (00:1A:7D:DA:71:13)"), None),
    ]
    with patch(_LOOKUP, return_value=devices) as lookup:
        sightings = async_scanner_sightings(hass, MOCK_ADDRESS)

    lookup.assert_called_once_with(hass, MOCK_ADDRESS, connectable=False)
    assert sightings == [
        ScannerSighting(
            source="AA:00:00:00:00:01", name="shelly-hall",
            scanner_type="ShellyBLEScanner", connectable=False, rssi=-60,
        ),
        ScannerSighting(
            source="hci0", name="hci0 (00:1A:7D:DA:71:13)",
            scanner_type="HaScanner", connectable=True, rssi=None,
        ),
    ]


async def test_cached_proxy_packet_keeps_its_original_age(hass: HomeAssistant) -> None:
    scanner = HaScanner("hall", "Hall proxy")
    scanner.discovered_device_timestamps = {MOCK_ADDRESS: 900.0}
    with (
        patch(_LOOKUP, return_value=[_scanner_device(scanner)]),
        patch("custom_components.melitta_barista.scanner_reach.time") as clock,
    ):
        clock.monotonic.return_value = 1000.0
        clock.time.return_value = 5000.0
        assert async_scanner_sightings(hass, MOCK_ADDRESS)[0].observed_at == 4900.0
        clock.monotonic.return_value += 60
        clock.time.return_value += 60
        assert async_scanner_sightings(hass, MOCK_ADDRESS)[0].observed_at == 4900.0


def test_last_registry_observation_survives_scanner_cache_expiry() -> None:
    client = MelittaBleClient(MOCK_ADDRESS)
    scanner = ShellyBLEScanner("hall", "Hall")
    sighting = ScannerSighting(scanner.source, scanner.name, "Shelly", False, -70, 100.0)
    expected = {"source": "hall", "timestamp": 100.0}
    assert bluetooth_observations(client, [sighting])["last_advertisement"] == expected
    assert bluetooth_observations(client, [])["last_advertisement"] == expected
    assert client.ble_device_source is None
    assert not client._reconnect_event.is_set()


async def test_local_scanner_uses_original_time_from_matching_manager_history(hass: HomeAssistant) -> None:
    devices = [
        _scanner_device(HaScanner("local", "Local")),
        _scanner_device(ShellyBLEScanner("other", "Other")),
    ]
    latest = SimpleNamespace(source="local", time=850.0)
    with (
        patch(_LOOKUP, return_value=devices),
        patch("custom_components.melitta_barista.scanner_reach.bluetooth.async_last_service_info",
              return_value=latest),
        patch("custom_components.melitta_barista.scanner_reach.time") as clock,
    ):
        clock.monotonic.return_value = 1000.0
        clock.time.return_value = 5000.0
        sightings = async_scanner_sightings(hass, MOCK_ADDRESS)
    assert [s.observed_at for s in sightings] == [4850.0, None]


async def test_sightings_survive_a_missing_bluetooth_manager(
    hass: HomeAssistant,
) -> None:
    """A registry that raises yields no sightings instead of an exception."""
    with patch(_LOOKUP, side_effect=RuntimeError("no bluetooth manager")):
        assert async_scanner_sightings(hass, MOCK_ADDRESS) == []


def test_advertisement_only_when_no_scanner_can_connect() -> None:
    """Only non-connectable sightings → their names, sorted and de-duplicated."""
    sightings = [
        _sighting("shelly-kitchen", connectable=False),
        _sighting("shelly-hall", connectable=False),
        _sighting("shelly-hall", connectable=False),
    ]
    assert advertisement_only_scanner_names(sightings) == [
        "shelly-hall", "shelly-kitchen",
    ]


def test_not_advertisement_only_when_a_connectable_scanner_sees_it() -> None:
    """One connectable route is enough — HA connects through that one."""
    sightings = [
        _sighting("shelly-hall", connectable=False),
        _sighting("esphome-kitchen", connectable=True),
    ]
    assert advertisement_only_scanner_names(sightings) == []


def test_not_advertisement_only_when_the_machine_is_not_seen() -> None:
    """An unseen machine is the ordinary off/out-of-range case, not this one."""
    assert advertisement_only_scanner_names([]) == []
