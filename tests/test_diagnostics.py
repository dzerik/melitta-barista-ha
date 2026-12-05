"""Tests for Melitta Barista Smart diagnostics."""

from __future__ import annotations

import json
import struct
from unittest.mock import MagicMock, PropertyMock

from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.melitta_barista.const import DOMAIN
from custom_components.melitta_barista.brands import get_profile
from custom_components.melitta_barista.diagnostics import (
    async_get_config_entry_diagnostics,
)

from . import MOCK_ADDRESS, MOCK_NAME


def _make_mock_client(
    *,
    connected: bool = True,
    firmware: str | None = "2.3.1",
    machine_type=None,
    model_name: str = "Melitta Barista Smart",
    status=None,
    total_cups: int | None = 42,
    cup_counters: dict[str, int] | None = None,
    profile_names: dict[int, str] | None = None,
    active_profile: int = 0,
) -> MagicMock:
    """Create a mock MelittaBleClient with all properties used by diagnostics."""
    client = MagicMock()
    type(client).connected = PropertyMock(return_value=connected)
    type(client).firmware_version = PropertyMock(return_value=firmware)
    type(client).machine_type = PropertyMock(return_value=machine_type)
    type(client).model_name = PropertyMock(return_value=model_name)
    type(client).status = PropertyMock(return_value=status)
    type(client).total_cups = PropertyMock(return_value=total_cups)
    type(client).cup_counters = PropertyMock(
        return_value=cup_counters if cup_counters is not None else {"Espresso": 10, "Coffee": 32}
    )
    type(client).profile_names = PropertyMock(
        return_value=profile_names if profile_names is not None else {0: "My Coffee", 1: "Guest"}
    )
    type(client).active_profile = PropertyMock(return_value=active_profile)
    type(client).ble_source_affinity = PropertyMock(return_value=None)
    type(client).ble_device_source = PropertyMock(return_value=None)
    type(client).last_connected_source = PropertyMock(return_value=None)
    client.last_valid_status_at = None
    type(client).source_migration_pending = PropertyMock(return_value=False)
    type(client).seen_ble_sources = PropertyMock(return_value={})
    return client


def _make_entry(
    *,
    address: str = MOCK_ADDRESS,
    name: str = MOCK_NAME,
    options: dict | None = None,
    runtime_data=None,
    unique_id: str | None = None,
) -> MockConfigEntry:
    """Create a MockConfigEntry with runtime_data."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_ADDRESS: address, CONF_NAME: name},
        options=options or {},
        version=1,
        unique_id=unique_id,
    )
    entry.runtime_data = runtime_data
    return entry


async def test_nivona_diagnostics_preserve_blocking_raw_message(hass: HomeAssistant):
    """An unmapped canonical manipulation must retain its actual error in diagnostics."""
    status = get_profile("nivona").parse_status(
        "900-light", struct.pack(">hhhh", 8, 0, 11, 0),
    )
    entry = _make_entry(runtime_data=_make_mock_client(status=status))
    entry.add_to_hass(hass)
    diagnostic = (await async_get_config_entry_diagnostics(hass, entry))["status"]
    assert diagnostic["raw_process"] == 8
    assert diagnostic["raw_sub_process"] == 0
    assert diagnostic["raw_message"] == 11
    assert diagnostic["message_key"] == "recipe_not_valid"
    assert diagnostic["status_profile_key"] == "ef698"
    assert diagnostic["brew_blocked"] is True
    assert diagnostic["prompt_confirmable"] is False
    assert diagnostic["is_ready"] is False
    assert json.loads(json.dumps(diagnostic)) == diagnostic


async def test_nivona_diagnostics_preserve_raw_frother_rinse_progress(hass: HomeAssistant):
    profile = get_profile("nivona")
    caps = profile.capabilities_for_model("795000000000000")
    status = profile.parse_status(
        caps.family_key, struct.pack(">hhhh", 13, 0, 0, 629),
        status_profile_key=caps.status_profile_key,
    )
    entry = _make_entry(runtime_data=_make_mock_client(status=status))
    entry.add_to_hass(hass)

    diagnostic = (await async_get_config_entry_diagnostics(hass, entry))["status"]

    assert diagnostic["raw_process"] == 13
    assert diagnostic["raw_progress"] == 629
    assert diagnostic["progress"] == 62


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


async def test_diagnostics_full_result_structure(hass: HomeAssistant) -> None:
    """Diagnostics returns all expected top-level keys with correct values."""
    client = _make_mock_client()
    entry = _make_entry(runtime_data=client, options={"poll_interval": 10.0})
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert set(result.keys()) == {
        "entry", "device", "status", "counters", "profiles", "options",
        "ble_trace", "domain_entries", "recovery", "bluetooth_affinity",
        # Additive block for the server-side narration path. The set
        # comparison stays exhaustive on purpose: diagnostics is the
        # maintainer's primary lens on a field install, and a section that
        # appears or vanishes unnoticed is exactly what this pins.
        "narration",
        # Which scanners see the machine and whether any can connect (#44).
        "bluetooth_reach", "recipes",
    }

    # Entry section
    assert result["entry"]["title"] == entry.title
    assert result["entry"]["source"] == entry.source
    assert result["entry"]["version"] == 1

    # Device section
    assert result["device"]["connected"] is True
    assert result["device"]["firmware"] == "2.3.1"
    assert result["device"]["model_name"] == "Melitta Barista Smart"

    # Counters section
    assert result["counters"]["total_cups"] == 42
    assert result["counters"]["per_recipe"] == {"Espresso": 10, "Coffee": 32}

    # Profiles section
    assert result["profiles"]["count"] == 2
    assert result["profiles"]["active_profile"] == 0
    assert result["profiles"]["names"] == {0: "My Coffee", 1: "Guest"}

    # Options section
    assert result["options"] == {"poll_interval": 10.0}

    # BLE trace section
    assert "recent_frames_raw" in result["ble_trace"]
    assert "frame_log_decoded" in result["ble_trace"]
    assert isinstance(result["ble_trace"]["recent_frames_raw"], list)
    assert isinstance(result["ble_trace"]["frame_log_decoded"], list)


async def test_diagnostics_bluetooth_affinity_redacts_mac_sources(
    hass: HomeAssistant,
) -> None:
    """Affinity diagnostics expose routing state without full adapter MACs."""
    client = _make_mock_client()
    type(client).ble_source_affinity = PropertyMock(return_value="11:22:33:44:55:66")
    type(client).ble_device_source = PropertyMock(return_value="11:22:33:44:55:66")
    type(client).last_connected_source = PropertyMock(return_value="11:22:33:44:55:66")
    type(client).source_migration_pending = PropertyMock(return_value=True)
    type(client).seen_ble_sources = PropertyMock(return_value={
        "11:22:33:44:55:66": 123.0,
        "proxy-kitchen": 456.0,
    })
    entry = _make_entry(runtime_data=client)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)
    affinity = result["bluetooth_affinity"]

    assert affinity["affinity_source"] == "11:22:**:**:**:**:66"
    assert affinity["current_device_source"] == "11:22:**:**:**:**:66"
    assert affinity["last_connected_source"] == "11:22:**:**:**:**:66"
    assert affinity["active_source"] == affinity["last_connected_source"]
    assert affinity["last_advertisement"] == {"source": "proxy-kitchen", "timestamp": 456.0}
    assert affinity["last_valid_status_at"] is None
    assert affinity["migration_pending"] is True
    assert affinity["seen_sources"] == {
        "11:22:**:**:**:**:66": 123.0,
        "proxy-kitchen": 456.0,
    }


async def test_panel_bluetooth_observations(hass: HomeAssistant) -> None:
    from custom_components.melitta_barista.panel_api import _ws_diagnostics

    client = _make_mock_client(connected=False)
    client.address = MOCK_ADDRESS
    client.last_valid_status_at = 100.0
    type(client).last_connected_source = PropertyMock(return_value="owner")
    type(client).ble_source_affinity = PropertyMock(return_value="owner")
    type(client).seen_ble_sources = PropertyMock(return_value={"owner": 98.0, "neighbor": 101.0})
    entry = _make_entry(runtime_data=client)
    entry.add_to_hass(hass)
    conn = MagicMock()
    _ws_diagnostics(hass, conn, {"id": 42, "entry_id": entry.entry_id})
    link = conn.send_result.call_args.args[1]["bluetooth"]
    assert link["connected"] is False
    assert link["active_source"] is None
    assert link["bound_source"] == "owner"
    assert link["last_advertisement"] == {"source": "neighbor", "timestamp": 101.0}
    assert link["last_valid_status_at"] == 100.0


async def test_diagnostics_bluetooth_reach_flags_advertisement_only(
    hass: HomeAssistant,
) -> None:
    """Scanner list redacts MAC sources, omits names and flags a Shelly-only view."""
    from unittest.mock import patch

    from custom_components.melitta_barista.scanner_reach import ScannerSighting

    shelly = ScannerSighting(
        source="AA:00:00:00:00:01", name="shelly1g4-hall (AA:00:00:00:00:01)",
        scanner_type="ShellyBLEScanner", connectable=False, rssi=-61,
    )
    entry = _make_entry(runtime_data=_make_mock_client())
    entry.add_to_hass(hass)

    with patch(
        "custom_components.melitta_barista.diagnostics.async_scanner_sightings",
        return_value=[shelly],
    ) as sightings:
        result = await async_get_config_entry_diagnostics(hass, entry)

    sightings.assert_called_once_with(hass, MOCK_ADDRESS)
    assert result["bluetooth_reach"] == {
        "scanners": [{
            "source": "AA:00:**:**:**:**:01",
            "type": "ShellyBLEScanner",
            "connectable": False,
            "rssi": -61,
        }],
        "advertisement_only": True,
    }


async def test_diagnostics_bluetooth_reach_without_bluetooth(
    hass: HomeAssistant,
) -> None:
    """No Bluetooth manager → an empty, still-downloadable block."""
    entry = _make_entry(runtime_data=_make_mock_client())
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["bluetooth_reach"] == {
        "scanners": [], "advertisement_only": False,
    }


async def test_diagnostics_address_redacted(hass: HomeAssistant) -> None:
    """BLE address is redacted in diagnostics output (privacy)."""
    client = _make_mock_client()
    entry = _make_entry(address="F1:23:45:67:89:AB", runtime_data=client)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    redacted = result["entry"]["address"]
    # Full address = "F1:23:45:67:89:AB" (17 chars)
    # Expected: "F1:23:**:**:**:**:AB"
    assert "F1:23" in redacted
    assert "AB" in redacted
    assert "45" not in redacted
    assert "67" not in redacted
    assert "89" not in redacted
    assert "**" in redacted


async def test_diagnostics_short_address_fully_redacted(hass: HomeAssistant) -> None:
    """Address shorter than 17 chars is fully redacted."""
    client = _make_mock_client()
    entry = _make_entry(address="SHORT", runtime_data=client)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["entry"]["address"] == "redacted"


async def test_diagnostics_empty_address_redacted(hass: HomeAssistant) -> None:
    """Empty address is fully redacted."""
    client = _make_mock_client()
    entry = _make_entry(address="", runtime_data=client)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["entry"]["address"] == "redacted"


async def test_diagnostics_no_address_key_redacted(hass: HomeAssistant) -> None:
    """Missing address key in data results in redacted."""
    client = _make_mock_client()
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_NAME: MOCK_NAME},  # no CONF_ADDRESS
        options={},
    )
    entry.runtime_data = client
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["entry"]["address"] == "redacted"


# ---------------------------------------------------------------------------
# Status: present vs None
# ---------------------------------------------------------------------------


async def test_diagnostics_with_status(hass: HomeAssistant) -> None:
    """When status is available, diagnostics includes process/sub_process/progress."""
    mock_status = MagicMock()
    mock_status.process = MagicMock()
    mock_status.process.__str__ = lambda self: "MachineProcess.READY"
    mock_status.sub_process = MagicMock()
    mock_status.sub_process.__str__ = lambda self: "SubProcess.NONE"
    mock_status.progress = 100
    mock_status.is_ready = True

    client = _make_mock_client(status=mock_status)
    entry = _make_entry(runtime_data=client)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["status"]["process"] == "MachineProcess.READY"
    assert result["status"]["sub_process"] == "SubProcess.NONE"
    assert result["status"]["progress"] == 100
    assert result["status"]["is_ready"] is True


async def test_diagnostics_status_none(hass: HomeAssistant) -> None:
    """When status is None, all status fields are None."""
    client = _make_mock_client(status=None)
    entry = _make_entry(runtime_data=client)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["status"]["process"] is None
    assert result["status"]["sub_process"] is None
    assert result["status"]["progress"] is None
    assert result["status"]["is_ready"] is None


# ---------------------------------------------------------------------------
# Machine type
# ---------------------------------------------------------------------------


async def test_diagnostics_machine_type_present(hass: HomeAssistant) -> None:
    """When machine_type is set, it appears as a string."""
    mock_type = MagicMock()
    mock_type.__str__ = lambda self: "MachineType.BARISTA_TS"

    client = _make_mock_client(machine_type=mock_type)
    entry = _make_entry(runtime_data=client)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["device"]["machine_type"] == "MachineType.BARISTA_TS"


async def test_diagnostics_machine_type_none(hass: HomeAssistant) -> None:
    """When machine_type is None, diagnostics shows None."""
    client = _make_mock_client(machine_type=None)
    entry = _make_entry(runtime_data=client)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["device"]["machine_type"] is None


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


async def test_diagnostics_empty_counters_and_profiles(hass: HomeAssistant) -> None:
    """Diagnostics works with empty counters and profiles."""
    client = _make_mock_client(
        cup_counters={},
        profile_names={},
        total_cups=0,
    )
    entry = _make_entry(runtime_data=client)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["counters"]["total_cups"] == 0
    assert result["counters"]["per_recipe"] == {}
    assert result["profiles"]["count"] == 0
    assert result["profiles"]["names"] == {}


async def test_diagnostics_disconnected_client(hass: HomeAssistant) -> None:
    """Diagnostics works when client is disconnected."""
    client = _make_mock_client(
        connected=False,
        firmware=None,
        total_cups=None,
    )
    entry = _make_entry(runtime_data=client)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["device"]["connected"] is False
    assert result["device"]["firmware"] is None
    assert result["counters"]["total_cups"] is None


async def test_diagnostics_empty_options(hass: HomeAssistant) -> None:
    """Diagnostics with no options returns empty dict for options."""
    client = _make_mock_client()
    entry = _make_entry(runtime_data=client, options={})
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["options"] == {}


# ---------------------------------------------------------------------------
# Issue #10: entry identity + duplicate visibility
# ---------------------------------------------------------------------------


async def test_diagnostics_entry_id_and_unique_id(hass: HomeAssistant) -> None:
    """entry_id is exported unredacted; unique_id is masked like the address."""
    client = _make_mock_client()
    entry = _make_entry(runtime_data=client, unique_id="aabbccddeeff")
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    assert result["entry"]["entry_id"] == entry.entry_id
    uid = result["entry"]["unique_id"]
    assert uid.startswith("aabb") and uid.endswith("ff")
    assert "ccddee" not in uid


async def test_diagnostics_unique_id_none_passthrough(hass: HomeAssistant) -> None:
    """unique_id=None is a diagnostic signal of its own — not 'redacted'."""
    client = _make_mock_client()
    entry = _make_entry(runtime_data=client, unique_id=None)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["entry"]["unique_id"] is None


async def test_diagnostics_unique_id_nonstandard_redacted(hass: HomeAssistant) -> None:
    client = _make_mock_client()
    entry = _make_entry(runtime_data=client, unique_id="short")
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["entry"]["unique_id"] == "redacted"


async def test_diagnostics_domain_entries_lists_duplicates(hass: HomeAssistant) -> None:
    """Two entries for the domain are both visible with masked unique_ids —
    the field case (issue #10) was two entries fighting over one machine."""
    client = _make_mock_client()
    entry = _make_entry(runtime_data=client, unique_id="aabbccddeeff")
    entry.add_to_hass(hass)
    twin = _make_entry(unique_id=None)
    twin.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    section = result["domain_entries"]
    assert section["count"] == 2
    listed = {e["entry_id"] for e in section["entries"]}
    assert listed == {entry.entry_id, twin.entry_id}
    current_flags = [e["is_current"] for e in section["entries"]]
    assert current_flags.count(True) == 1
    for e in section["entries"]:
        assert "ccddee" not in (e["unique_id"] or "")


async def test_diagnostics_recovery_block(hass: HomeAssistant) -> None:
    """The recovery block exports the bond state machine audit trail."""
    from custom_components.melitta_barista.bond_state import BondStateMachine
    from custom_components.melitta_barista.const import FAILURE_AUTH

    client = _make_mock_client()
    client._consecutive_connect_failures = 3
    client._last_failure_class = FAILURE_AUTH
    client._ble_link_seen = True
    client._auth_fail_seen = True
    client._unpaired_this_episode = False
    machine = BondStateMachine()
    machine.on_cycle_failure(FAILURE_AUTH)
    client.bond = machine
    entry = _make_entry(runtime_data=client)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    rec = result["recovery"]
    assert rec["consecutive_connect_failures"] == 3
    assert rec["last_failure_class"] == FAILURE_AUTH
    assert rec["bond"]["state"] == "suspect"
    assert rec["bond"]["auth_fail_cycles"] == 1
    assert rec["bond"]["history"], "bond_ops audit trail must not be empty"


# ---------------------------------------------------------------------------
# Narration block (§5.4 / ruling M11)
#
# This is the maintainer's lens on the two questions a narration bug report
# actually asks: "the event has no `description`" (a cold or wrong-locale
# string cache) and "no event fired at all" (the detector's latches). It must
# therefore survive every degenerate state, and it must never carry
# user-authored free text.
# ---------------------------------------------------------------------------


async def test_diagnostics_narration_block_on_a_cold_install(
    hass: HomeAssistant,
) -> None:
    """With nothing stashed, the block reports absence rather than raising.

    This is the shape a bug report has when the preload failed: the section is
    present (so its absence in a real download means something else), and every
    field says "nothing here" instead of blowing up the download.
    """
    client = _make_mock_client()
    entry = _make_entry(runtime_data=client)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    narration = result["narration"]
    assert narration["locale"] is None
    assert narration["narration_keys"] is None
    assert narration["ui_strings_resolution"] == {}
    assert narration["ui_strings_cached_locales"] == []
    assert narration["detector"] is None
    # A MagicMock client answers `brew_intent` with a MagicMock; the summary
    # is isinstance-guarded precisely so a stray object cannot reach the JSON.
    assert narration["brew_intent"] is None


async def test_diagnostics_narration_block_reports_warm_caches(
    hass: HomeAssistant,
) -> None:
    """A warm install exposes the resolved locale, key count and detector state."""
    from custom_components.melitta_barista.event import lifecycle_detector_key

    client = _make_mock_client()
    entry = _make_entry(runtime_data=client)
    entry.add_to_hass(hass)

    detector = MagicMock()
    detector.state_snapshot.return_value = {"brewing": True, "prev_process": "PRODUCT"}
    hass.data.setdefault(DOMAIN, {}).update({
        "narration_locale": "de",
        "narration_strings": {f"narration.key{i}": "x" for i in range(41)},
        "ui_strings_resolution": {"requested": "de-DE", "resolved": "de"},
        "ui_strings_cache": {"de": {}, "en": {}},
        lifecycle_detector_key(entry.entry_id): detector,
    })

    result = await async_get_config_entry_diagnostics(hass, entry)

    narration = result["narration"]
    assert narration["locale"] == "de"
    assert narration["narration_keys"] == 41
    assert narration["ui_strings_resolution"] == {"requested": "de-DE", "resolved": "de"}
    assert narration["ui_strings_cached_locales"] == ["de", "en"]
    assert narration["detector"] == {"brewing": True, "prev_process": "PRODUCT"}


async def test_diagnostics_narration_survives_a_broken_detector(
    hass: HomeAssistant,
) -> None:
    """A detector that raises or answers with junk must not break the download.

    The subsystem being diagnosed is the one most likely to be broken, so the
    block degrades to `detector: None` rather than propagating.
    """
    from custom_components.melitta_barista.event import lifecycle_detector_key

    client = _make_mock_client()
    entry = _make_entry(runtime_data=client)
    entry.add_to_hass(hass)

    exploding = MagicMock()
    exploding.state_snapshot.side_effect = RuntimeError("latch is wedged")
    hass.data.setdefault(DOMAIN, {})[
        lifecycle_detector_key(entry.entry_id)
    ] = exploding

    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["narration"]["detector"] is None

    # A non-dict snapshot is equally refused: it would otherwise put a
    # non-serialisable object into the JSON download.
    junk = MagicMock()
    junk.state_snapshot.return_value = ["not", "a", "mapping"]
    hass.data[DOMAIN][lifecycle_detector_key(entry.entry_id)] = junk

    result = await async_get_config_entry_diagnostics(hass, entry)
    assert result["narration"]["detector"] is None


async def test_diagnostics_brew_intent_reports_facts_but_redacts_names(
    hass: HomeAssistant,
) -> None:
    """The staged intent is summarised without leaking user-authored text (M12).

    Recipe and profile names are the two free-text fields a user can put
    anything into, so they are reported as booleans. The whole block is
    serialised and searched here rather than asserting field by field: a future
    field that quietly carries a name through would pass a narrower test.
    """
    import json
    from time import monotonic

    from custom_components.melitta_barista.lifecycle import BrewIntent

    intent = BrewIntent(
        noted_at=monotonic(),
        recipe_source="sommelier",
        recipe_key="cappuccino",
        recipe_name="Anna's secret nightcap",
        profile=2,
        profile_name="Anna",
        two_cups=True,
        slot=3,
        components=({"component": "milk"}, {"component": "coffee"}),
        ha_cancelled=False,
    )
    client = _make_mock_client()
    type(client).brew_intent = PropertyMock(return_value=intent)
    entry = _make_entry(runtime_data=client)
    entry.add_to_hass(hass)

    result = await async_get_config_entry_diagnostics(hass, entry)

    summary = result["narration"]["brew_intent"]
    assert summary["recipe_source"] == "sommelier"
    assert summary["recipe_key"] == "cappuccino"
    assert summary["profile"] == 2
    assert summary["two_cups"] is True
    assert summary["slot"] == 3
    assert summary["component_count"] == 2
    assert summary["ha_cancelled"] is False
    assert summary["age_s"] < 5.0
    # The names are present as facts, absent as strings.
    assert summary["has_recipe_name"] is True
    assert summary["has_profile_name"] is True
    blob = json.dumps(result["narration"])
    assert "Anna" not in blob
    assert "nightcap" not in blob


async def test_nicr778_care_comparison_uses_published_states_without_ble(hass):
    from homeassistant.helpers import entity_registry as er

    client = _make_mock_client()
    client.capabilities = get_profile("nivona").capabilities_for_dis_model({"model": "NICR 778"})
    client.address = MOCK_ADDRESS
    entry = _make_entry(runtime_data=client, address=MOCK_ADDRESS)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    for key, state in (("filter_warning", "1"), ("care_flag_642", "0")):
        entity = registry.async_get_or_create(
            "sensor", DOMAIN, f"{MOCK_ADDRESS}_stat_{key}", config_entry=entry,
            suggested_object_id=f"renamed_{key}",
        )
        hass.states.async_set(entity.entity_id, state)
    diagnostic = await async_get_config_entry_diagnostics(hass, entry)
    readings = diagnostic["care_sensor_states"]
    assert set(readings) == {"105", "215", "217", "620", "621", "630", "640", "641", "642"}
    assert readings["641"]["state"] == "1"
    assert readings["642"]["state"] == "0"
    assert readings["641"]["last_changed"] == hass.states.get("sensor.renamed_filter_warning").last_changed.isoformat()
    assert readings["630"]["state"] is None
    client.read_statistic.assert_not_called()
    client.capabilities = get_profile("nivona").capabilities_for("700")
    assert "care_sensor_states" not in await async_get_config_entry_diagnostics(hass, entry)
