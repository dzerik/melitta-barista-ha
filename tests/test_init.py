"""Tests for integration setup, unload, and legacy cleanup."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bleak.exc import BleakError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.bond_state import BondState
from custom_components.melitta_barista.const import (
    DOMAIN,
    SOURCE_AFFINITY_LOSS_GRACE_SECONDS,
)

from . import MOCK_ADDRESS, MOCK_CONFIG_DATA


def _mock_client():
    """Create a MelittaBleClient mock."""
    client = MagicMock()
    client.address = MOCK_ADDRESS
    client.connected = False
    client.status = None
    client.firmware_version = None
    client.machine_type = None
    client.model_name = "Melitta Barista"
    client.selected_recipe = None
    client.active_profile = 0
    client.freestyle_name = "Custom"
    client.freestyle_process1 = "coffee"
    client.freestyle_intensity1 = "medium"
    client.freestyle_portion1_ml = 40
    client.freestyle_temperature1 = "normal"
    client.freestyle_shots1 = "one"
    client.freestyle_process2 = "none"
    client.freestyle_intensity2 = "medium"
    client.freestyle_portion2_ml = 0
    client.freestyle_temperature2 = "normal"
    client.freestyle_shots2 = "none"
    client.set_ble_device = MagicMock()
    client.ble_source_affinity = None
    client.ble_device_source = None
    client.last_connected_source = None
    client.source_migration_pending = False
    client.seen_ble_sources = {}
    client.waiting_for_machine = False
    client.episode_looks_like_power_off = MagicMock(return_value=False)
    client.set_source_learned_callback = MagicMock()
    client.set_source_available_callback = MagicMock()
    client.add_status_callback = MagicMock()
    client.add_connection_callback = MagicMock()
    client.connect = AsyncMock(return_value=True)
    client.disconnect = AsyncMock()
    client.start_polling = MagicMock()
    # Recovery-layer plumbing the connect loop touches (0.87.2): a REAL
    # _wait_backoff bound to the mock so wake-up semantics stay testable.
    client._reconnect_event = asyncio.Event()
    client._consecutive_connect_failures = 0
    client._external_loop_active = False
    client._wait_backoff = (
        lambda delay: MelittaBleClient._wait_backoff(client, delay)
    )
    client.profile_names = {0: "My Coffee"}
    client.directkey_recipes = {}
    # Real Melitta profile + capabilities for the capability-driven gating
    # in entity factories. PR-31/32: shared layers no longer test brand_slug.
    from custom_components.melitta_barista.brands import MelittaProfile  # noqa: PLC0415
    client.brand = MelittaProfile()
    client.capabilities = client.brand.capabilities_for("barista_ts")
    # Scalar cache generation: feeds the connection sensor's contract
    # fingerprint (json-serialized, UI Contract §5.1).
    client.recipe_cache_generation = 0
    client.read_setting = AsyncMock(return_value=None)
    client.write_setting = AsyncMock(return_value=True)
    client.read_recipe = AsyncMock(return_value=None)
    client.write_recipe = AsyncMock(return_value=True)
    client.brew_mycoffee_slot = AsyncMock(return_value=True)
    client.my_coffee_slots = None
    return client


@pytest.fixture
def mock_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data=MOCK_CONFIG_DATA,
        unique_id="aabbccddeeff",
    )


async def test_setup_entry(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    """Test successful setup of a config entry."""
    mock_entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.melitta_barista.MelittaBleClient",
            return_value=_mock_client(),
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_ble_device_from_address",
            return_value=None,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_register_callback",
            return_value=lambda: None,
        ),
    ):
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_entry.state is ConfigEntryState.LOADED


async def _setup_with_config_dir(hass, mock_entry, config_dir):
    """Run async_setup_entry with a controlled config dir; return the client."""
    mock_entry.add_to_hass(hass)
    hass.config.config_dir = str(config_dir)
    client = _mock_client()
    with (
        patch(
            "custom_components.melitta_barista.MelittaBleClient",
            return_value=client,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_ble_device_from_address",
            return_value=None,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_register_callback",
            return_value=lambda: None,
        ),
    ):
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()
    return client


async def test_setup_entry_brand_logo_absent_caches_none(
    hass: HomeAssistant, mock_entry: MockConfigEntry, tmp_path
) -> None:
    """UI Contract §3.10: no user file under www/ ⇒ cached logo_url is None."""
    client = await _setup_with_config_dir(hass, mock_entry, tmp_path)
    assert client.brand_logo_url is None


async def test_setup_entry_brand_logo_present_caches_local_url(
    hass: HomeAssistant, mock_entry: MockConfigEntry, tmp_path
) -> None:
    """UI Contract §3.10: user-placed <config>/www/melitta_barista/<brand>.png
    is detected once at setup and cached as the /local/... URL."""
    logo_dir = tmp_path / "www" / "melitta_barista"
    logo_dir.mkdir(parents=True)
    (logo_dir / "melitta.png").write_bytes(b"\x89PNG")
    client = await _setup_with_config_dir(hass, mock_entry, tmp_path)
    assert client.brand_logo_url == "/local/melitta_barista/melitta.png"


async def test_bluez_bootstrap_is_hint_until_encrypted_source_is_learned(
    hass: HomeAssistant, mock_entry: MockConfigEntry,
) -> None:
    """BlueZ Paired is a 10s-bounded hint, never persisted before handshake."""
    source = "11:22:33:44:55:66"
    device = MagicMock()
    client = _mock_client()
    source_store = MagicMock()
    source_store.async_load = AsyncMock(return_value={})
    source_store.async_save = AsyncMock()
    source_store.async_delay_save = MagicMock()
    bond_store = MagicMock()
    bond_store.async_load = AsyncMock(return_value=None)
    bond_store.async_delay_save = MagicMock()

    async def bounded(awaitable, *, timeout):
        assert timeout == 10.0
        return await awaitable

    mock_entry.add_to_hass(hass)
    with (
        patch(
            "custom_components.melitta_barista.Store",
            side_effect=[source_store, bond_store],
        ),
        patch(
            "custom_components.melitta_barista.MelittaBleClient",
            return_value=client,
        ) as ctor,
        patch(
            "custom_components.melitta_barista.ble_agent.async_get_paired_adapter_source",
            new=AsyncMock(return_value=source),
        ),
        patch(
            "custom_components.melitta_barista.asyncio.wait_for",
            side_effect=bounded,
        ),
        patch(
            "custom_components.melitta_barista._ble_device_for_source",
            return_value=device,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_register_callback",
            return_value=lambda: None,
        ),
        patch(
            "custom_components.melitta_barista.sommelier_api._async_get_db",
            new=AsyncMock(return_value=None),
        ),
    ):
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()

    kwargs = ctor.call_args.kwargs
    assert kwargs["ble_source_affinity"] is None
    assert kwargs["ble_source_hint"] == source
    assert kwargs["ble_device_source"] == source
    source_store.async_save.assert_not_awaited()

    learned = client.set_source_learned_callback.call_args.args[0]
    learned(source)
    source_store.async_delay_save.assert_called_once()
    save_factory = source_store.async_delay_save.call_args.args[0]
    assert save_factory()["bonded_source"] == source


async def test_bluez_bootstrap_timeout_continues_in_automatic_mode(
    hass: HomeAssistant, mock_entry: MockConfigEntry,
) -> None:
    """A wedged bluetoothd probe cannot stall config-entry setup."""
    client = _mock_client()
    source_store = MagicMock()
    source_store.async_load = AsyncMock(return_value={})
    source_store.async_delay_save = MagicMock()
    bond_store = MagicMock()
    bond_store.async_load = AsyncMock(return_value=None)
    bond_store.async_delay_save = MagicMock()

    async def time_out(awaitable, *, timeout):
        assert timeout == 10.0
        awaitable.close()
        raise asyncio.TimeoutError

    mock_entry.add_to_hass(hass)
    with (
        patch(
            "custom_components.melitta_barista.Store",
            side_effect=[source_store, bond_store],
        ),
        patch(
            "custom_components.melitta_barista.MelittaBleClient",
            return_value=client,
        ) as ctor,
        patch(
            "custom_components.melitta_barista.ble_agent.async_get_paired_adapter_source",
            new=AsyncMock(return_value="11:22:33:44:55:66"),
        ),
        patch(
            "custom_components.melitta_barista.asyncio.wait_for",
            side_effect=time_out,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_ble_device_from_address",
            return_value=None,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_register_callback",
            return_value=lambda: None,
        ),
        patch(
            "custom_components.melitta_barista.sommelier_api._async_get_db",
            new=AsyncMock(return_value=None),
        ),
    ):
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()

    kwargs = ctor.call_args.kwargs
    assert kwargs["ble_source_affinity"] is None
    assert kwargs["ble_source_hint"] is None
    assert kwargs["ble_device_source"] is None


async def test_pre_affinity_auth_wedge_still_surfaces_repair_and_reload(
    hass: HomeAssistant, mock_entry: MockConfigEntry,
) -> None:
    """Unknown source blocks unpair, not user-facing recovery or safe reload."""
    client = await _setup_entry_with_client(hass, mock_entry, _mock_client())
    client.ble_source_affinity = None
    client.source_migration_pending = False
    client.bond._state = BondState.MISMATCH
    repair_cb = client.set_repair_callback.call_args.args[0]

    with patch(
        "custom_components.melitta_barista.ir.async_create_issue",
    ) as create_issue, patch(
        "custom_components.melitta_barista._async_repair_pairing",
        new=AsyncMock(),
    ) as repair:
        repair_cb()
        await hass.async_block_till_done()

    assert any(
        call.kwargs.get("translation_key") == "pairing_wedged"
        for call in create_issue.call_args_list
    )
    repair.assert_awaited_once_with(hass, mock_entry)


async def test_power_off_episode_suppresses_card_and_reload(
    hass: HomeAssistant, mock_entry: MockConfigEntry,
) -> None:
    """Evening power-off pattern (issue #10): no false pairing_wedged card,
    and no pointless proxy reload while the machine is simply off."""
    client = await _setup_entry_with_client(hass, mock_entry, _mock_client())
    client.source_migration_pending = False
    client.episode_looks_like_power_off = MagicMock(return_value=True)
    repair_cb = client.set_repair_callback.call_args.args[0]

    with patch(
        "custom_components.melitta_barista.ir.async_create_issue",
    ) as create_issue, patch(
        "custom_components.melitta_barista._async_repair_pairing",
        new=AsyncMock(),
    ) as repair:
        repair_cb()
        await hass.async_block_till_done()

    assert not any(
        call.kwargs.get("translation_key") == "pairing_wedged"
        for call in create_issue.call_args_list
    )
    repair.assert_not_awaited()


async def test_non_power_off_episode_still_fires_card_and_reload(
    hass: HomeAssistant, mock_entry: MockConfigEntry,
) -> None:
    """A present-and-rejecting device keeps the pre-fix repair behaviour."""
    client = await _setup_entry_with_client(hass, mock_entry, _mock_client())
    client.source_migration_pending = False
    client.episode_looks_like_power_off = MagicMock(return_value=False)
    repair_cb = client.set_repair_callback.call_args.args[0]

    with patch(
        "custom_components.melitta_barista.ir.async_create_issue",
    ) as create_issue, patch(
        "custom_components.melitta_barista._async_repair_pairing",
        new=AsyncMock(),
    ) as repair:
        repair_cb()
        await hass.async_block_till_done()

    assert any(
        call.kwargs.get("translation_key") == "pairing_wedged"
        for call in create_issue.call_args_list
    )
    repair.assert_awaited_once_with(hass, mock_entry)


@pytest.mark.parametrize(("proxy", "action"), [
    (None, "local BLE reconnect"), ("esphome", "ESPHome proxy entry reload"),
])
async def test_recovery_limit_reports_attempts_and_transport(
    hass, mock_entry, caplog, proxy, action,
):
    client = await _setup_entry_with_client(hass, mock_entry)
    repair_cb = client.set_repair_callback.call_args.args[0]
    with patch("custom_components.melitta_barista._find_proxy_entry_for_address", return_value=proxy), \
            patch("custom_components.melitta_barista._async_repair_pairing", new=AsyncMock()) as repair:
        for _ in range(4):
            repair_cb()
        await hass.async_block_till_done()
    assert repair.await_count == 3
    assert f"Skipping {action}" in caplog.text
    assert "3 automatic recovery attempts" in caplog.text


async def test_pre_affinity_bond_destruction_still_surfaces_reset_issue(
    hass: HomeAssistant, mock_entry: MockConfigEntry,
) -> None:
    """PAIRING_REQUIRED remains visible even before source affinity is learned."""
    client = await _setup_entry_with_client(hass, mock_entry, _mock_client())
    client.ble_source_affinity = None

    with patch(
        "custom_components.melitta_barista.ir.async_create_issue",
    ) as create_issue:
        client.bond.on_bond_destroyed(
            op="proxy_unpair_attempted_unconfirmed", trigger="rung3",
        )

    assert client.bond.state is BondState.PAIRING_REQUIRED
    assert any(
        item.kwargs.get("translation_key") == "bond_reset_required"
        for item in create_issue.call_args_list
    )


async def test_source_loss_grace_creates_repair_issue_only_after_grace(
    hass: HomeAssistant, mock_entry: MockConfigEntry,
) -> None:
    """A proven missing source visible elsewhere gets delayed migration UX."""
    source = "11:22:33:44:55:66"
    client = _mock_client()
    client.ble_source_affinity = source
    client = await _setup_entry_with_client(hass, mock_entry, client)
    available_cb = client.set_source_available_callback.call_args.args[0]

    seen_elsewhere = MagicMock()
    seen_elsewhere.scanner.source = "AA:BB:CC:DD:EE:00"
    with patch(
        "custom_components.melitta_barista._ble_source_available",
        return_value=False,
    ), patch(
        "custom_components.melitta_barista.bluetooth.async_scanner_devices_by_address",
        return_value=[seen_elsewhere],
    ), patch(
        "custom_components.melitta_barista._time_monotonic",
        side_effect=[100.0, 100.0 + SOURCE_AFFINITY_LOSS_GRACE_SECONDS + 1],
    ), patch(
        "custom_components.melitta_barista.ir.async_create_issue",
    ) as create_issue:
        assert available_cb(source) is False
        assert not any(
            call.kwargs.get("translation_key") == "ble_source_unavailable"
            for call in create_issue.call_args_list
        )
        assert available_cb(source) is False

    assert any(
        call.kwargs.get("translation_key") == "ble_source_unavailable"
        for call in create_issue.call_args_list
    )


async def test_unload_entry(hass: HomeAssistant, mock_entry: MockConfigEntry) -> None:
    """Test unloading a config entry."""
    mock_entry.add_to_hass(hass)
    client = _mock_client()

    with (
        patch(
            "custom_components.melitta_barista.MelittaBleClient",
            return_value=client,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_ble_device_from_address",
            return_value=None,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_register_callback",
            return_value=lambda: None,
        ),
    ):
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()
        assert await hass.config_entries.async_unload(mock_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_entry.state is ConfigEntryState.NOT_LOADED
    client.disconnect.assert_awaited_once()
    assert not hass.services.has_service(DOMAIN, "refresh_recipes")


async def test_legacy_cleanup_removes_old_entities(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test that legacy per-recipe button entities are cleaned up on setup."""
    mock_entry.add_to_hass(hass)

    # Pre-create legacy entities in the registry
    registry = er.async_get(hass)
    for recipe_val in range(200, 205):
        registry.async_get_or_create(
            "button",
            DOMAIN,
            f"{MOCK_ADDRESS}_brew_{recipe_val}",
            config_entry=mock_entry,
        )

    assert len(er.async_entries_for_config_entry(registry, mock_entry.entry_id)) == 5

    with (
        patch(
            "custom_components.melitta_barista.MelittaBleClient",
            return_value=_mock_client(),
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_ble_device_from_address",
            return_value=None,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_register_callback",
            return_value=lambda: None,
        ),
    ):
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()

    # Legacy entities should be removed
    remaining = [
        e for e in er.async_entries_for_config_entry(registry, mock_entry.entry_id)
        if "_brew_2" in e.unique_id  # legacy pattern: _brew_200, _brew_201, ...
    ]
    assert len(remaining) == 0


async def test_legacy_cleanup_removes_named_entities(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test that legacy named recipe button entities are cleaned up."""
    mock_entry.add_to_hass(hass)

    registry = er.async_get(hass)
    # Create legacy entities with named unique_ids
    for name in ("espresso", "americano", "cappuccino"):
        registry.async_get_or_create(
            "button",
            DOMAIN,
            f"{MOCK_ADDRESS}_brew_{name}",
            config_entry=mock_entry,
        )

    assert len(er.async_entries_for_config_entry(registry, mock_entry.entry_id)) == 3

    with (
        patch(
            "custom_components.melitta_barista.MelittaBleClient",
            return_value=_mock_client(),
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_ble_device_from_address",
            return_value=None,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_register_callback",
            return_value=lambda: None,
        ),
    ):
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()

    remaining = [
        e for e in er.async_entries_for_config_entry(registry, mock_entry.entry_id)
        if "_brew_" in e.unique_id and "_brew_freestyle" not in e.unique_id
    ]
    assert len(remaining) == 0


# ---------------------------------------------------------------------------
# Helper: common patches for async_setup
# ---------------------------------------------------------------------------

def _setup_patches(client=None):
    """Return a tuple of context managers that patch BLE + client for setup."""
    if client is None:
        client = _mock_client()
    return (
        patch(
            "custom_components.melitta_barista.MelittaBleClient",
            return_value=client,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_ble_device_from_address",
            return_value=None,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_register_callback",
            return_value=lambda: None,
        ),
    )




async def _setup_entry_with_client(hass, mock_entry, client=None):
    """Set up the integration with a mock client and return the client."""
    if client is None:
        client = _mock_client()
    mock_entry.add_to_hass(hass)
    p1, p2, p3 = _setup_patches(client)
    with p1, p2, p3:
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()
    return client


async def test_cached_presence_does_not_report_an_advertisement(hass, mock_entry):
    setup_client = await _setup_entry_with_client(hass, mock_entry)
    owner = "11:22:33:44:55:66"
    client = MelittaBleClient(MOCK_ADDRESS, ble_source_affinity=owner)
    client._external_loop_active = True
    setup_client.ble_source_affinity = owner
    setup_client.set_ble_device.side_effect = client.set_ble_device
    present = setup_client.set_presence_callback.call_args.args[0]
    with patch("custom_components.melitta_barista._ble_device_for_source", return_value=MagicMock()):
        assert present()
    assert not client._reconnect_event.is_set()
    assert not client.seen_ble_sources
    client.set_ble_device(MagicMock(), source=owner)
    assert client._reconnect_event.is_set()


async def test_passive_advertisement_is_remembered_without_waking_reconnect(hass, mock_entry):
    """Only connectable callbacks can adopt a device or wake the BLE transport."""
    transport = MelittaBleClient(MOCK_ADDRESS)
    transport._external_loop_active = True
    setup_client = _mock_client()
    setup_client.set_ble_device.side_effect = transport.set_ble_device
    setup_client.record_ble_sighting.side_effect = transport.record_ble_sighting
    mock_entry.add_to_hass(hass)
    client_patch, cache_patch, callbacks_patch = _setup_patches(setup_client)
    with client_patch, cache_patch, callbacks_patch as register:
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()

    def advertise(source, connectable):
        info = MagicMock(source=source, connectable=connectable, time=10.0)
        for call in register.call_args_list:
            _, listener, matcher, _ = call.args
            if connectable or not matcher.get("connectable", True):
                listener(info, None)

    with patch("custom_components.melitta_barista.observation_timestamp", return_value=100.0):
        advertise("passive", False)
        assert transport.seen_ble_sources == {"passive": 100.0}
        assert transport.ble_device_source is None
        assert not transport._reconnect_event.is_set()
        advertise("active", True)
    assert transport.ble_device_source == "active"
    assert transport._reconnect_event.is_set()
    setup_client.set_ble_device.assert_called_once()


async def test_quiet_unrelated_scanner_cannot_trigger_recovery(hass, mock_entry):
    client = await _setup_entry_with_client(hass, mock_entry)
    starved = client.set_scanner_starved_callback.call_args.args[0]
    quiet = MagicMock(connectable=True)
    quiet.time_since_last_detection.return_value = 600
    busy = MagicMock(connectable=True)
    busy.time_since_last_detection.return_value = 2
    with patch("custom_components.melitta_barista.bluetooth.async_current_scanners",
               return_value=[quiet, busy]):
        assert not starved()
        busy.time_since_last_detection.return_value = 600
        assert starved()


# ---------------------------------------------------------------------------
# Legacy cleanup — Format 3 (wildcard _brew_ pattern)
# ---------------------------------------------------------------------------


async def test_legacy_cleanup_preserves_current_registry_ids(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """An offline restart must not delete or recreate modern recipe controls."""
    from custom_components.melitta_barista import _async_cleanup_legacy_recipe_buttons

    mock_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    saved = []
    for suffix in ("brew_mycoffee_slot_0", "brew_mycoffee_slot_10", "reset_brew_overrides", "brew_freestyle"):
        item = registry.async_get_or_create(
            "button", DOMAIN, f"{MOCK_ADDRESS}_{suffix}", config_entry=mock_entry,
        )
        saved.append(registry.async_update_entity(item.entity_id, name="Kitchen"))
    for _ in range(2):
        _async_cleanup_legacy_recipe_buttons(hass, mock_entry, MOCK_ADDRESS)
        for item in saved:
            actual = registry.async_get(item.entity_id)
            assert actual is not None
            assert (actual.id, actual.name) == (item.id, "Kitchen")


async def test_legacy_cleanup_format3_wildcard_pattern(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test that Format 3 cleanup removes _brew_ entities not matching current IDs."""
    mock_entry.add_to_hass(hass)
    registry = er.async_get(hass)

    # Create entities that match Format 3 pattern (not numeric, not named recipe)
    registry.async_get_or_create(
        "button", DOMAIN,
        f"{MOCK_ADDRESS}_brew_custom_thing",
        config_entry=mock_entry,
    )
    # These should NOT be removed (current valid entities)
    registry.async_get_or_create(
        "button", DOMAIN,
        f"{MOCK_ADDRESS}_brew",
        config_entry=mock_entry,
    )
    registry.async_get_or_create(
        "button", DOMAIN,
        f"{MOCK_ADDRESS}_brew_freestyle",
        config_entry=mock_entry,
    )

    p1, p2, p3 = _setup_patches()
    with p1, p2, p3:
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()

    remaining = er.async_entries_for_config_entry(registry, mock_entry.entry_id)
    remaining_ids = [e.unique_id for e in remaining]

    # _brew_custom_thing should be removed
    assert f"{MOCK_ADDRESS}_brew_custom_thing" not in remaining_ids
    # _brew and _brew_freestyle should remain
    assert f"{MOCK_ADDRESS}_brew" in remaining_ids
    assert f"{MOCK_ADDRESS}_brew_freestyle" in remaining_ids


# ---------------------------------------------------------------------------
# BLE device cache errors
# ---------------------------------------------------------------------------


async def test_setup_ble_device_cache_error(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test setup continues when BLEDevice cache lookup raises an error."""
    mock_entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.melitta_barista.MelittaBleClient",
            return_value=_mock_client(),
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_ble_device_from_address",
            side_effect=AttributeError("no bluetooth"),
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_register_callback",
            return_value=lambda: None,
        ),
    ):
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_entry.state is ConfigEntryState.LOADED


# ---------------------------------------------------------------------------
# Bluetooth callback registration error
# ---------------------------------------------------------------------------


async def test_setup_bluetooth_callback_registration_error(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test setup continues when bluetooth callback registration fails."""
    mock_entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.melitta_barista.MelittaBleClient",
            return_value=_mock_client(),
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_ble_device_from_address",
            return_value=None,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_register_callback",
            side_effect=KeyError("no adapter"),
        ),
    ):
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_entry.state is ConfigEntryState.LOADED


# ---------------------------------------------------------------------------
# _async_connect_and_poll — failure paths
# ---------------------------------------------------------------------------


async def test_connect_and_poll_connect_returns_false_then_succeeds() -> None:
    """Test backoff retry when connect() returns False, then succeeds."""
    from custom_components.melitta_barista import _async_connect_and_poll

    client = _mock_client()
    client.connect = AsyncMock(side_effect=[False, True])
    client._reconnect_event = asyncio.Event()

    await _async_connect_and_poll(
        client,
        poll_interval=30,
        initial_delay=0,
        reconnect_delay=0.01,
        reconnect_max_delay=0.02,
    )

    assert client.connect.await_count == 2
    client.start_polling.assert_called_once_with(interval=30)


async def test_connect_and_poll_bleak_error_then_succeeds() -> None:
    """Test backoff retry when connect() raises BleakError."""
    from custom_components.melitta_barista import _async_connect_and_poll

    client = _mock_client()
    client.connect = AsyncMock(side_effect=[BleakError("timeout"), True])
    client._reconnect_event = asyncio.Event()

    await _async_connect_and_poll(
        client,
        poll_interval=30,
        initial_delay=0,
        reconnect_delay=0.01,
        reconnect_max_delay=0.02,
    )

    assert client.connect.await_count == 2
    client.start_polling.assert_called_once()


async def test_connect_and_poll_unexpected_error_then_succeeds() -> None:
    """Test backoff retry when connect() raises an unexpected exception."""
    from custom_components.melitta_barista import _async_connect_and_poll

    client = _mock_client()
    client.connect = AsyncMock(side_effect=[RuntimeError("unexpected"), True])
    client._reconnect_event = asyncio.Event()

    await _async_connect_and_poll(
        client,
        poll_interval=30,
        initial_delay=0,
        reconnect_delay=0.01,
        reconnect_max_delay=0.02,
    )

    assert client.connect.await_count == 2
    client.start_polling.assert_called_once()


async def test_connect_and_poll_woken_by_ble_advertisement() -> None:
    """Test that _reconnect_event wakes up the backoff wait early."""
    from custom_components.melitta_barista import _async_connect_and_poll

    client = _mock_client()
    call_count = 0

    async def _connect_side_effect():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            # First call fails; set event to wake up early
            asyncio.get_event_loop().call_soon(client._reconnect_event.set)
            return False
        return True

    client.connect = AsyncMock(side_effect=_connect_side_effect)
    client._reconnect_event = asyncio.Event()

    await _async_connect_and_poll(
        client,
        poll_interval=30,
        initial_delay=0,
        reconnect_delay=60,  # long delay — event should wake us up before this
        reconnect_max_delay=120,
    )

    assert client.connect.await_count == 2
    client.start_polling.assert_called_once()


# ---------------------------------------------------------------------------
# Service registration — idempotent (already registered)
# ---------------------------------------------------------------------------


async def test_services_registered_only_once(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test that services are not re-registered on second setup."""
    client = _mock_client()
    with patch(
        "custom_components.melitta_barista.sommelier_api._async_get_db",
        new_callable=AsyncMock,
        return_value=None,
    ):
        await _setup_entry_with_client(hass, mock_entry, client)

        # Services should be registered
        assert hass.services.has_service(DOMAIN, "brew_freestyle")
        assert hass.services.has_service(DOMAIN, "brew_directkey")
        assert hass.services.has_service(DOMAIN, "save_directkey")
        assert hass.services.has_service(DOMAIN, "refresh_recipes")

        # Set up a second entry — should not re-register
        mock_entry2 = MockConfigEntry(
            domain=DOMAIN,
            data=MOCK_CONFIG_DATA,
            unique_id="112233445566",
        )
        mock_entry2.add_to_hass(hass)
        client2 = _mock_client()
        client2.address = "11:22:33:44:55:66"
        p1, p2, p3 = _setup_patches(client2)
        with p1, p2, p3:
            assert await hass.config_entries.async_setup(mock_entry2.entry_id)
            await hass.async_block_till_done()

        # Still registered (no error)
        assert hass.services.has_service(DOMAIN, "brew_freestyle")


# ---------------------------------------------------------------------------
# Service handlers — brew_freestyle
# ---------------------------------------------------------------------------


async def test_handle_brew_freestyle_success(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test brew_freestyle service handler calls client.brew_freestyle."""
    from custom_components.melitta_barista.protocol import MachineRecipe, RecipeComponent

    client = _mock_client()
    client.directkey_recipes = {0: {0: MachineRecipe(
        recipe_id=302, component1=RecipeComponent(process=1, blend=0, reserve=17),
        component2=RecipeComponent(process=1, reserve=23),
    )}}
    client.brew_freestyle = AsyncMock(return_value=True)
    await _setup_entry_with_client(hass, mock_entry, client)

    # Create an entity in the registry so _find_client can resolve it
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "button", DOMAIN,
        f"{MOCK_ADDRESS}_brew",
        config_entry=mock_entry,
    )
    entity_id = registry.async_get_entity_id("button", DOMAIN, f"{MOCK_ADDRESS}_brew")

    await hass.services.async_call(
        DOMAIN, "brew_freestyle",
        {
            "entity_id": entity_id,
            "name": "TestBrew",
            "source_recipe_id": 302,
            "process1": "coffee",
            "intensity1": "medium",
            "aroma1": "standard",
            "portion1_ml": 50,
            "temperature1": "normal",
            "shots1": "one",
            "process2": "none",
            "two_cups": False,
        },
        blocking=True,
    )

    client.brew_freestyle.assert_awaited_once()
    kw = client.brew_freestyle.call_args
    assert kw.kwargs["name"] == "TestBrew"
    assert kw.kwargs["two_cups"] is False
    assert kw.kwargs["component1"].reserve == 17
    assert kw.kwargs["component2"].reserve == 0  # changed process uses Freestyle defaults
    assert kw.kwargs["component1"].blend == 0  # exact saved machine default
    assert kw.kwargs["component2"].blend == 1  # existing omitted-field default

    # A stale editor must not dispatch a different or default recipe.
    from homeassistant.exceptions import ServiceValidationError
    with pytest.raises(ServiceValidationError, match="source recipe"):
        await hass.services.async_call(
            DOMAIN, "brew_freestyle", {"entity_id": entity_id, "source_recipe_id": 382},
            blocking=True,
        )
    client.brew_freestyle.assert_awaited_once()


async def test_handle_brew_freestyle_client_not_found(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test brew_freestyle raises ServiceValidationError when no client found."""
    from homeassistant.exceptions import ServiceValidationError

    client = _mock_client()
    await _setup_entry_with_client(hass, mock_entry, client)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "brew_freestyle",
            {
                "entity_id": "button.nonexistent",
                "name": "Test",
                "process1": "coffee",
            },
            blocking=True,
        )


async def test_handle_brew_freestyle_returns_false(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test brew_freestyle raises HomeAssistantError when client returns False."""
    from homeassistant.exceptions import HomeAssistantError

    client = _mock_client()
    client.brew_freestyle = AsyncMock(return_value=False)
    await _setup_entry_with_client(hass, mock_entry, client)

    registry = er.async_get(hass)
    registry.async_get_or_create(
        "button", DOMAIN,
        f"{MOCK_ADDRESS}_brew",
        config_entry=mock_entry,
    )
    entity_id = registry.async_get_entity_id("button", DOMAIN, f"{MOCK_ADDRESS}_brew")

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN, "brew_freestyle",
            {
                "entity_id": entity_id,
                "name": "Test",
                "process1": "coffee",
            },
            blocking=True,
        )

    client.brew_freestyle.assert_awaited_once()


# ---------------------------------------------------------------------------
# Service handlers — brew_directkey
# ---------------------------------------------------------------------------


async def test_handle_brew_directkey_success(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test brew_directkey service handler calls client.brew_directkey."""
    client = _mock_client()
    client.brew_directkey = AsyncMock(return_value=True)
    await _setup_entry_with_client(hass, mock_entry, client)

    registry = er.async_get(hass)
    registry.async_get_or_create(
        "button", DOMAIN,
        f"{MOCK_ADDRESS}_brew",
        config_entry=mock_entry,
    )
    entity_id = registry.async_get_entity_id("button", DOMAIN, f"{MOCK_ADDRESS}_brew")

    await hass.services.async_call(
        DOMAIN, "brew_directkey",
        {
            "entity_id": entity_id,
            "category": "espresso",
            "two_cups": False,
        },
        blocking=True,
    )

    client.brew_directkey.assert_awaited_once()
    args = client.brew_directkey.call_args
    from custom_components.melitta_barista.const import DirectKeyCategory
    assert args[0][0] == DirectKeyCategory.ESPRESSO
    assert args[1]["two_cups"] is False


async def test_handle_brew_directkey_client_not_found(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test brew_directkey raises ServiceValidationError when no client found."""
    from homeassistant.exceptions import ServiceValidationError

    client = _mock_client()
    await _setup_entry_with_client(hass, mock_entry, client)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "brew_directkey",
            {
                "entity_id": "button.nonexistent",
                "category": "espresso",
            },
            blocking=True,
        )


async def test_handle_brew_directkey_returns_false(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test brew_directkey raises HomeAssistantError when client returns False."""
    from homeassistant.exceptions import HomeAssistantError

    client = _mock_client()
    client.brew_directkey = AsyncMock(return_value=False)
    await _setup_entry_with_client(hass, mock_entry, client)

    registry = er.async_get(hass)
    registry.async_get_or_create(
        "button", DOMAIN,
        f"{MOCK_ADDRESS}_brew",
        config_entry=mock_entry,
    )
    entity_id = registry.async_get_entity_id("button", DOMAIN, f"{MOCK_ADDRESS}_brew")

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN, "brew_directkey",
            {
                "entity_id": entity_id,
                "category": "cappuccino",
                "two_cups": True,
            },
            blocking=True,
        )

    client.brew_directkey.assert_awaited_once()


# ---------------------------------------------------------------------------
# Service handlers — save_directkey
# ---------------------------------------------------------------------------


async def test_handle_save_directkey_success(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test save_directkey service handler calls client.write_profile_recipe."""
    client = _mock_client()
    client.write_profile_recipe = AsyncMock(return_value=True)
    client.active_profile = 2
    await _setup_entry_with_client(hass, mock_entry, client)

    registry = er.async_get(hass)
    registry.async_get_or_create(
        "button", DOMAIN,
        f"{MOCK_ADDRESS}_brew",
        config_entry=mock_entry,
    )
    entity_id = registry.async_get_entity_id("button", DOMAIN, f"{MOCK_ADDRESS}_brew")

    await hass.services.async_call(
        DOMAIN, "save_directkey",
        {
            "entity_id": entity_id,
            "category": "latte_macchiato",
            "process1": "coffee",
            "intensity1": "medium",
            "aroma1": "standard",
            "portion1_ml": 40,
            "temperature1": "normal",
            "shots1": "one",
            "process2": "milk",
            "intensity2": "medium",
            "aroma2": "standard",
            "portion2_ml": 100,
            "temperature2": "normal",
            "shots2": "none",
        },
        blocking=True,
    )

    client.write_profile_recipe.assert_awaited_once()
    args = client.write_profile_recipe.call_args[0]
    # profile_id defaults to client.active_profile (2)
    assert args[0] == 2
    from custom_components.melitta_barista.const import DirectKeyCategory
    assert args[1] == DirectKeyCategory.LATTE_MACCHIATO


async def test_handle_save_directkey_with_explicit_profile(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test save_directkey with an explicit profile_id."""
    client = _mock_client()
    client.write_profile_recipe = AsyncMock(return_value=True)
    client.active_profile = 0
    await _setup_entry_with_client(hass, mock_entry, client)

    registry = er.async_get(hass)
    registry.async_get_or_create(
        "button", DOMAIN,
        f"{MOCK_ADDRESS}_brew",
        config_entry=mock_entry,
    )
    entity_id = registry.async_get_entity_id("button", DOMAIN, f"{MOCK_ADDRESS}_brew")

    await hass.services.async_call(
        DOMAIN, "save_directkey",
        {
            "entity_id": entity_id,
            "category": "water",
            "profile_id": 5,
            "process1": "water",
        },
        blocking=True,
    )

    args = client.write_profile_recipe.call_args[0]
    assert args[0] == 5


async def test_handle_save_directkey_client_not_found(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test save_directkey raises ServiceValidationError when no client found."""
    from homeassistant.exceptions import ServiceValidationError

    client = _mock_client()
    await _setup_entry_with_client(hass, mock_entry, client)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "save_directkey",
            {
                "entity_id": "button.nonexistent",
                "category": "espresso",
                "process1": "coffee",
            },
            blocking=True,
        )


async def test_handle_save_directkey_returns_false(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test save_directkey raises HomeAssistantError when write returns False."""
    from homeassistant.exceptions import HomeAssistantError

    client = _mock_client()
    client.write_profile_recipe = AsyncMock(return_value=False)
    await _setup_entry_with_client(hass, mock_entry, client)

    registry = er.async_get(hass)
    registry.async_get_or_create(
        "button", DOMAIN,
        f"{MOCK_ADDRESS}_brew",
        config_entry=mock_entry,
    )
    entity_id = registry.async_get_entity_id("button", DOMAIN, f"{MOCK_ADDRESS}_brew")

    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            DOMAIN, "save_directkey",
            {
                "entity_id": entity_id,
                "category": "milk",
                "process1": "milk",
            },
            blocking=True,
        )

    client.write_profile_recipe.assert_awaited_once()


# ---------------------------------------------------------------------------
# Options update listener
# ---------------------------------------------------------------------------


async def test_update_listener_reloads_entry(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Test that _async_update_listener triggers a config entry reload."""
    client = _mock_client()
    await _setup_entry_with_client(hass, mock_entry, client)

    assert mock_entry.state is ConfigEntryState.LOADED

    # Trigger options update — this calls _async_update_listener which reloads
    p1, p2, p3 = _setup_patches(_mock_client())
    with p1, p2, p3:
        hass.config_entries.async_update_entry(
            mock_entry, options={"poll_interval": 60}
        )
        await hass.async_block_till_done()

    assert mock_entry.state is ConfigEntryState.LOADED


def test_time_platform_included_in_platforms():
    """Platform.TIME must be in PLATFORMS so time.py is forwarded."""
    from homeassistant.const import Platform

    from custom_components.melitta_barista import PLATFORMS

    assert Platform.TIME in PLATFORMS


@pytest.mark.parametrize(("brand", "own_timers", "removed"), [
    ("melitta", True, True),
    ("nivona", True, False),
    ("melitta", False, False),
])
async def test_migrate_timer_entities_on_setup_and_reload(
    hass: HomeAssistant, brand: str, own_timers: bool, removed: bool,
) -> None:
    """Only retire the old timer controls belonging to the Melitta entry."""
    entry = MockConfigEntry(
        domain=DOMAIN, version=3, minor_version=1,
        data={**MOCK_CONFIG_DATA, "brand": brand},
    )
    entry.add_to_hass(hass)
    other_entry = MockConfigEntry(domain=DOMAIN)
    other_entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old_controls = [
        registry.async_get_or_create(
            domain, DOMAIN, f"{MOCK_ADDRESS}_{suffix}",
            config_entry=entry if own_timers else other_entry,
            suggested_object_id=f"renamed_{suffix}",
        )
        for domain, suffix in (("switch", "switch_12"), ("number", "setting_13"))
    ]
    kept = [
        registry.async_get_or_create(domain, DOMAIN, uid, config_entry=entry)
        for domain, uid in (
            ("select", f"{MOCK_ADDRESS}_setting_13"),
            ("select", f"{MOCK_ADDRESS}_switch_12"),
            ("number", f"{MOCK_ADDRESS}_setting_14"),
            ("switch", f"{MOCK_ADDRESS}_switch_16"),
            ("number", "11:22:33:44:55:66_setting_13"),
        )
    ]

    with (
        patch("custom_components.melitta_barista.async_setup_entry", return_value=True),
        patch("custom_components.melitta_barista.async_unload_entry", return_value=True),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        assert all((registry.async_get(e.entity_id) is None) == removed for e in old_controls)
        assert entry.minor_version == 2
        assert await hass.config_entries.async_reload(entry.entry_id)
        assert await hass.config_entries.async_unload(entry.entry_id)

    assert all((registry.async_get(e.entity_id) is None) == removed for e in old_controls)
    assert all(registry.async_get(e.entity_id) is not None for e in kept)


@pytest.mark.parametrize("collision", [False, True])
async def test_migrate_timer_preserves_registry_preferences(hass, device_registry, collision):
    """Keep the old timer's local settings and let HA resolve competing object IDs."""
    from custom_components.melitta_barista import async_migrate_entry

    entry = MockConfigEntry(domain=DOMAIN, version=3, minor_version=1, data=MOCK_CONFIG_DATA)
    entry.add_to_hass(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, MOCK_ADDRESS)},
    )
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "number", DOMAIN, f"{MOCK_ADDRESS}_setting_13", suggested_object_id="machine_auto_off_after",
        config_entry=entry, device_id=device.id,
    )
    old = registry.async_update_entity(
        old.entity_id, new_entity_id="number.night_timer", name="Night timer",
        area_id="kitchen", labels={"coffee"}, aliases={"Brewer timer"}, icon="mdi:sleep",
        hidden_by=er.RegistryEntryHider.USER, disabled_by=er.RegistryEntryDisabler.USER,
    )
    if collision:
        occupied = registry.async_get_or_create("select", "other", "other_timer",
                                                suggested_object_id="night_timer")

    assert await async_migrate_entry(hass, entry)
    entity_id = registry.async_get_entity_id("select", DOMAIN, f"{MOCK_ADDRESS}_setting_auto_off_after")
    assert entity_id == ("select.night_timer_2" if collision else "select.night_timer")
    new = registry.async_get(entity_id)
    for key in ("config_entry_id", "device_id", "name", "area_id", "labels", "aliases",
                "icon", "hidden_by", "disabled_by"):
        assert getattr(new, key) == getattr(old, key)
    assert registry.async_get(old.entity_id) is None
    if collision:
        assert registry.async_get(occupied.entity_id) == occupied


@pytest.mark.parametrize("renamed", [True, False])
async def test_migrate_timer_only_precreates_a_customized_select(hass, renamed):
    """Preserve an object ID renamed on its own and let setup create untouched timers."""
    from custom_components.melitta_barista import async_migrate_entry

    entry = MockConfigEntry(domain=DOMAIN, version=3, minor_version=1, data=MOCK_CONFIG_DATA)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "switch", DOMAIN, f"{MOCK_ADDRESS}_switch_12", config_entry=entry,
        suggested_object_id="machine_energy_saving",
    )
    if renamed:
        registry.async_update_entity(old.entity_id, new_entity_id="switch.break_timer")
    assert await async_migrate_entry(hass, entry)
    assert registry.async_get_entity_id(
        "select", DOMAIN, f"{MOCK_ADDRESS}_setting_energy_saving",
    ) == ("select.break_timer" if renamed else None)


async def test_migrate_timer_without_id_regeneration_keeps_machine_prefix(hass, monkeypatch):
    """A user-chosen device prefix can still end with the standard setting name."""
    from custom_components.melitta_barista import async_migrate_entry

    entry = MockConfigEntry(domain=DOMAIN, version=3, minor_version=1, data=MOCK_CONFIG_DATA)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    monkeypatch.delattr(type(registry), "async_regenerate_entity_id")
    old = registry.async_get_or_create(
        "number", DOMAIN, f"{MOCK_ADDRESS}_setting_13", config_entry=entry,
        suggested_object_id="machine_auto_off_after",
    )
    registry.async_update_entity(old.entity_id, new_entity_id="number.kitchen_auto_off_after")
    assert await async_migrate_entry(hass, entry)
    assert registry.async_get_entity_id(
        "select", DOMAIN, f"{MOCK_ADDRESS}_setting_auto_off_after",
    ) == "select.kitchen_auto_off_after"


async def test_migrate_timer_preserves_enabled_override(hass):
    """An enabled timer stays enabled when the entry disables new entities."""
    from custom_components.melitta_barista import async_migrate_entry

    entry = MockConfigEntry(
        domain=DOMAIN, version=3, minor_version=1, data=MOCK_CONFIG_DATA,
        pref_disable_new_entities=True,
    )
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "switch", DOMAIN, f"{MOCK_ADDRESS}_switch_12", config_entry=entry,
        suggested_object_id="machine_energy_saving",
    )
    registry.async_update_entity(old.entity_id, disabled_by=None)
    assert await async_migrate_entry(hass, entry)
    entity_id = registry.async_get_entity_id("select", DOMAIN, f"{MOCK_ADDRESS}_setting_energy_saving")
    assert entity_id is not None
    assert registry.async_get(entity_id).disabled_by is None


async def test_migrate_timer_keeps_existing_select_preferences(hass):
    """A select already registered by its unique ID keeps its own preferences."""
    from custom_components.melitta_barista import async_migrate_entry

    entry = MockConfigEntry(domain=DOMAIN, version=3, minor_version=1, data=MOCK_CONFIG_DATA)
    entry.add_to_hass(hass)
    registry = er.async_get(hass)
    old = registry.async_get_or_create("switch", DOMAIN, f"{MOCK_ADDRESS}_switch_12", config_entry=entry)
    registry.async_update_entity(old.entity_id, name="Old name")
    existing = registry.async_get_or_create("select", DOMAIN, f"{MOCK_ADDRESS}_setting_energy_saving", config_entry=entry)
    existing = registry.async_update_entity(existing.entity_id, name="Current name", labels={"keep"})
    assert await async_migrate_entry(hass, entry)
    assert registry.async_get(existing.entity_id) == existing
    assert registry.async_get(old.entity_id) is None


class TestMigrateEntryV2ToV3:
    """Entity-registry slug renames for Nivona stat sensors (PR B / v0.77.0).

    Old (v0.76.x) Nivona installations had `BrandStatSensor` entities
    with two now-incorrect slugs:
    - `warm_milk` on 8000 family — should be `hot_milk`.
    - `lungo` on 1030 family — should be `coffee`.

    On migration to v3, async_migrate_entry rewrites the entity
    registry's unique_id so HA's statistics history follows the rename.
    """

    async def test_v2_to_v3_renames_warm_milk_to_hot_milk(
        self, hass: HomeAssistant,
    ) -> None:
        from homeassistant.helpers import entity_registry as er

        from custom_components.melitta_barista import async_migrate_entry
        from custom_components.melitta_barista.const import (
            CONF_BRAND, DOMAIN,
        )

        entry = MockConfigEntry(
            domain=DOMAIN,
            data={**MOCK_CONFIG_DATA, CONF_BRAND: "nivona"},
            version=2,
            unique_id="aabbccddeeff",
        )
        entry.add_to_hass(hass)

        registry = er.async_get(hass)
        registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{MOCK_ADDRESS}_stat_warm_milk",
            suggested_object_id="stat_warm_milk_8000",
        )

        assert await async_migrate_entry(hass, entry) is True

        # Old unique_id is gone, new one is present.
        assert registry.async_get_entity_id(
            "sensor", DOMAIN, f"{MOCK_ADDRESS}_stat_warm_milk",
        ) is None
        new_eid = registry.async_get_entity_id(
            "sensor", DOMAIN, f"{MOCK_ADDRESS}_stat_hot_milk",
        )
        assert new_eid is not None
        assert entry.version == 3

    async def test_v2_to_v3_renames_lungo_to_coffee(
        self, hass: HomeAssistant,
    ) -> None:
        from homeassistant.helpers import entity_registry as er

        from custom_components.melitta_barista import async_migrate_entry
        from custom_components.melitta_barista.const import (
            CONF_BRAND, DOMAIN,
        )

        entry = MockConfigEntry(
            domain=DOMAIN,
            data={**MOCK_CONFIG_DATA, CONF_BRAND: "nivona"},
            version=2,
            unique_id="aabbccddeeff2",
        )
        entry.add_to_hass(hass)

        registry = er.async_get(hass)
        registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{MOCK_ADDRESS}_stat_lungo",
            suggested_object_id="stat_lungo_1030",
        )

        assert await async_migrate_entry(hass, entry) is True

        assert registry.async_get_entity_id(
            "sensor", DOMAIN, f"{MOCK_ADDRESS}_stat_lungo",
        ) is None
        assert registry.async_get_entity_id(
            "sensor", DOMAIN, f"{MOCK_ADDRESS}_stat_coffee",
        ) is not None

    async def test_v2_to_v3_skips_melitta(
        self, hass: HomeAssistant,
    ) -> None:
        """Melitta entries have different sensors — rename must be no-op."""
        from homeassistant.helpers import entity_registry as er

        from custom_components.melitta_barista import async_migrate_entry
        from custom_components.melitta_barista.const import (
            CONF_BRAND, DEFAULT_BRAND, DOMAIN,
        )

        entry = MockConfigEntry(
            domain=DOMAIN,
            data={**MOCK_CONFIG_DATA, CONF_BRAND: DEFAULT_BRAND},
            version=2,
            unique_id="aabbccddeeff3",
        )
        entry.add_to_hass(hass)

        registry = er.async_get(hass)
        # If a Melitta install somehow had a `warm_milk` stat entity
        # (it shouldn't — Melitta uses different sensors), the migration
        # must leave it untouched.
        registry.async_get_or_create(
            "sensor",
            DOMAIN,
            f"{MOCK_ADDRESS}_stat_warm_milk",
            suggested_object_id="melitta_should_not_be_touched",
        )

        assert await async_migrate_entry(hass, entry) is True

        assert registry.async_get_entity_id(
            "sensor", DOMAIN, f"{MOCK_ADDRESS}_stat_warm_milk",
        ) is not None
        assert entry.version == 3


def test_heavy_modules_imported_at_module_level():
    """Issue #34: pydantic chain must load in the executor, not the event loop.

    HA imports the integration package itself in the import executor, so
    module-level imports of `.sommelier_api` / `.panel_api` (which pull in
    pydantic) are safe. A first-time lazy import inside async_setup_entry
    runs in the event loop and trips HA's blocking-call detector
    ("Detected blocking call to import_module ... panel_api.py, line 18").
    """
    import ast
    from pathlib import Path

    import custom_components.melitta_barista as init_module

    tree = ast.parse(Path(init_module.__file__).read_text())
    top_level_relative_imports = set()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.level == 1:
            if node.module is None:  # `from . import panel_api, ...`
                top_level_relative_imports.update(a.name for a in node.names)
            else:  # `from .panel_api import ...`
                top_level_relative_imports.add(node.module)
    assert "sommelier_api" in top_level_relative_imports
    assert "panel_api" in top_level_relative_imports


# ---------------------------------------------------------------------------
# Narration string preload (spec §2.7 / §4.7)
#
# Two asset families, deliberately kept apart:
#   * `ui_strings/`        — the SERVED bundle; the renderer borrows
#                            `recipes.name.*` and `status.manipulation.*`.
#   * `narration_strings/` — UNSERVED; no WS command, no `strings_version`,
#                            no `contract_fingerprint` input.
# Both are warmed at setup so the `event` entity can render a sentence from a
# BLE callback without touching the filesystem.
# ---------------------------------------------------------------------------

NARRATION_MODULE = "custom_components.melitta_barista.narration"


def _stub_narration_module(resolved="de", locale_map=None, en_map=None, calls=None):
    """Build an importable stand-in for `.narration` with a recording loader.

    W5 owns the preload plumbing but not `narration.py` itself, and these tests
    must pin the plumbing whether or not the real module is present. Injecting
    the stub into `sys.modules` also keeps the assertions independent of the
    real loader's future resolution behaviour.
    """
    import types

    module = types.ModuleType(NARRATION_MODULE)

    def load_narration_strings(language):
        if calls is not None:
            calls.append(language)
        return (
            resolved,
            dict(locale_map if locale_map is not None else {"narration.two_cups": "zwei Tassen"}),
            dict(en_map if en_map is not None else {"narration.two_cups": "two cups"}),
        )

    module.load_narration_strings = load_narration_strings
    return module


async def _setup_with_language(hass, mock_entry, language, narration_module=None):
    """Set up the entry with a chosen HA language, optionally stubbing narration."""
    import contextlib
    import sys

    hass.config.language = language
    mock_entry.add_to_hass(hass)
    with contextlib.ExitStack() as stack:
        for patcher in _setup_patches():
            stack.enter_context(patcher)
        if narration_module is not None:
            stack.enter_context(
                patch.dict(sys.modules, {NARRATION_MODULE: narration_module})
            )
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()


async def test_setup_preloads_ui_strings_for_en_and_the_ha_language(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Setup warms the shared i18n cache for English and the HA language."""
    await _setup_with_language(hass, mock_entry, "de")

    domain_data = hass.data[DOMAIN]
    assert domain_data["ui_strings_resolution"]["en"] == "en"
    assert domain_data["ui_strings_resolution"]["de"] == "de"
    # the merged map is the en-overlaid one the renderer needs
    assert "recipes.name.cappuccino" in domain_data["ui_strings_cache"]["de"]
    assert "status.manipulation.FILL_WATER" in domain_data["ui_strings_cache"]["de"]


async def test_preload_populates_the_very_cache_the_ws_handler_uses(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """`get_cached_ui_strings` hands back the identical object `i18n/get` serves."""
    from custom_components.melitta_barista import panel_api

    await _setup_with_language(hass, mock_entry, "de")

    cached = panel_api.get_cached_ui_strings(hass, "de")
    assert cached is hass.data[DOMAIN]["ui_strings_cache"]["de"]


async def test_get_cached_ui_strings_is_none_on_a_cold_cache(
    hass: HomeAssistant,
) -> None:
    """A cold cache is `None`, never an exception and never a lazy file read."""
    from custom_components.melitta_barista import panel_api

    assert panel_api.get_cached_ui_strings(hass, "de") is None
    hass.data[DOMAIN] = {"ui_strings_resolution": {}, "ui_strings_cache": {}}
    assert panel_api.get_cached_ui_strings(hass, "de") is None


async def test_preload_reads_each_locale_from_disk_exactly_once(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """A warm cache short-circuits: no executor hop, no second file read."""
    from custom_components.melitta_barista import panel_api

    real = panel_api._load_ui_strings
    seen: list[str] = []

    def _counting(locale):
        seen.append(locale)
        return real(locale)

    with patch.object(panel_api, "_load_ui_strings", _counting):
        await _setup_with_language(hass, mock_entry, "de")
        assert sorted(seen) == ["de", "en"]

        assert await panel_api.async_preload_ui_strings(hass, "de") == "de"
        assert await panel_api.async_preload_ui_strings(hass, "en") == "en"
        assert sorted(seen) == ["de", "en"]


async def test_preload_resolves_a_regional_tag_to_its_base_language(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """`de-DE` resolves to `de`; the requested spelling still finds the map."""
    from custom_components.melitta_barista import panel_api

    await _setup_with_language(hass, mock_entry, "de-DE")

    assert hass.data[DOMAIN]["ui_strings_resolution"]["de-DE"] == "de"
    assert (
        panel_api.get_cached_ui_strings(hass, "de-DE")
        is hass.data[DOMAIN]["ui_strings_cache"]["de"]
    )


async def test_setup_stashes_the_three_narration_maps(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """The resolved locale plus the raw locale/en maps land in `hass.data`."""
    calls: list[str] = []
    await _setup_with_language(
        hass, mock_entry, "de", _stub_narration_module(calls=calls)
    )

    assert calls == ["de"]
    domain_data = hass.data[DOMAIN]
    assert domain_data["narration_locale"] == "de"
    assert domain_data["narration_strings"] == {"narration.two_cups": "zwei Tassen"}
    assert domain_data["narration_strings_en"] == {"narration.two_cups": "two cups"}


async def test_narration_preload_failure_never_breaks_setup(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """A broken loader costs the sentence, not the config entry."""
    import types

    broken = types.ModuleType(NARRATION_MODULE)

    def _boom(language):
        raise OSError("narration assets unreadable")

    broken.load_narration_strings = _boom

    await _setup_with_language(hass, mock_entry, "de", broken)

    assert mock_entry.state is ConfigEntryState.LOADED
    assert "narration_locale" not in hass.data[DOMAIN]
    assert "narration_strings" not in hass.data[DOMAIN]
    assert "narration_strings_en" not in hass.data[DOMAIN]
    # the ui_strings half still succeeded and is still usable
    assert "en" in hass.data[DOMAIN]["ui_strings_cache"]


async def test_language_change_repreloads_both_string_sources(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """`core_config_updated` with a new language re-warms both families."""
    import sys

    calls: list[str] = []
    module = _stub_narration_module(resolved="de", calls=calls)
    await _setup_with_language(hass, mock_entry, "de", module)
    assert calls == ["de"]

    module.load_narration_strings = _stub_narration_module(
        resolved="ru",
        locale_map={"narration.two_cups": "две чашки"},
        calls=calls,
    ).load_narration_strings

    with patch.dict(sys.modules, {NARRATION_MODULE: module}):
        await hass.config.async_update(language="ru")
        await hass.async_block_till_done()

    assert calls == ["de", "ru"]
    assert hass.data[DOMAIN]["narration_locale"] == "ru"
    assert hass.data[DOMAIN]["narration_strings"] == {"narration.two_cups": "две чашки"}
    assert "ru" in hass.data[DOMAIN]["ui_strings_cache"]


async def test_unrelated_core_config_update_does_not_repreload(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """The event carries no payload, so the listener compares the language itself."""
    import sys

    calls: list[str] = []
    module = _stub_narration_module(calls=calls)
    await _setup_with_language(hass, mock_entry, "de", module)
    assert calls == ["de"]

    with patch.dict(sys.modules, {NARRATION_MODULE: module}):
        hass.bus.async_fire(EVENT_CORE_CONFIG_UPDATE)
        await hass.async_block_till_done()
        await hass.config.async_update(currency="EUR")
        await hass.async_block_till_done()

    assert calls == ["de"]


async def test_language_change_listener_is_removed_on_unload(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """Unloading the entry drops the listener; a later change re-preloads nothing."""
    import sys

    calls: list[str] = []
    module = _stub_narration_module(calls=calls)
    await _setup_with_language(hass, mock_entry, "de", module)

    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    await hass.async_block_till_done()

    with patch.dict(sys.modules, {NARRATION_MODULE: module}):
        await hass.config.async_update(language="ru")
        await hass.async_block_till_done()

    assert calls == ["de"]


def test_narration_en_asset_carries_exactly_the_mandatory_keys() -> None:
    """`narration_strings/en.json` is a flat 67-key map, canonically formatted.

    67 = the 45 mandatory sentence keys (41 + the four
    `narration.event.brew_finished.shape.*` sentences) plus the 22 optional
    `narration.drink.*` spoken names (M18), which only `en` and the six
    non-Latin-script locales carry. The exhaustive key derivation lives with the
    renderer's own asset tests; this is the shape/count guard that travels with
    the file W5 authored.
    """
    import json
    from pathlib import Path

    import custom_components.melitta_barista as init_module

    path = Path(init_module.__file__).parent / "narration_strings" / "en.json"
    raw = path.read_text(encoding="utf-8")
    data = json.loads(raw)

    assert isinstance(data, dict)
    assert len(data) == 67
    assert all(key.startswith("narration.") for key in data)
    assert all(isinstance(value, str) and value.strip() for value in data.values())
    # same canonical dump as ui_strings/, so a re-sort is never a diff
    assert raw == json.dumps(
        data, ensure_ascii=False, indent=2, sort_keys=True
    ) + "\n"


def test_narration_strings_are_not_served_over_the_i18n_endpoint() -> None:
    """Ruling M1: narration is server-side only — never an `i18n/get` domain."""
    from custom_components.melitta_barista import panel_api

    assert "narration" not in panel_api._I18N_DOMAINS
    assert len(panel_api._I18N_DOMAINS) == 7


async def test_easy_clean_opt_out_revokes_before_reload(
    hass: HomeAssistant, mock_entry: MockConfigEntry,
) -> None:
    """Revoke the old client's permission before HA begins an asynchronous reload."""
    from custom_components.melitta_barista import _async_update_listener, _runtime_configuration

    client = _mock_client()
    mock_entry.runtime_data = client
    configured = _runtime_configuration(mock_entry)
    configured["options"]["auto_confirm_easy_clean"] = True

    async def reload_entry(entry_id):
        assert entry_id == mock_entry.entry_id
        client.set_auto_confirm_easy_clean.assert_called_once_with(False)

    with patch.object(hass.config_entries, "async_reload", side_effect=reload_entry) as reload:
        await _async_update_listener(hass, mock_entry, configured=configured)
        reload.assert_awaited_once()


@pytest.mark.parametrize("configured", [None, "22:33:44:55:66:77"])
async def test_peer_address_cannot_own_its_own_bond(hass, mock_entry, configured):
    """Restart from a corrupt automatic hint without erasing any real bond."""
    from custom_components.melitta_barista.const import CONF_BLUETOOTH_SOURCE

    bad = MOCK_ADDRESS.lower().replace(":", "-")
    proxy = "11:22:33:44:55:66"
    client = _mock_client()
    store = MagicMock()
    store.async_load = AsyncMock(return_value={"bonded_source": bad})
    bonds = MagicMock()
    bonds.async_load = AsyncMock(return_value=None)
    mock_entry.add_to_hass(hass)
    if configured:
        hass.config_entries.async_update_entry(mock_entry, options={CONF_BLUETOOTH_SOURCE: configured})
    with (
        patch("custom_components.melitta_barista.Store", side_effect=[store, bonds]),
        patch("custom_components.melitta_barista.MelittaBleClient", return_value=client) as ctor,
        patch("custom_components.melitta_barista.ble_agent.async_get_paired_adapter_source", new=AsyncMock(return_value=None)),
        patch("custom_components.melitta_barista.bluetooth.async_register_callback", return_value=lambda: None),
        patch("custom_components.melitta_barista.sommelier_api._async_get_db", new=AsyncMock(return_value=None)),
    ):
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()
    assert ctor.call_args.kwargs["ble_source_affinity"] == configured
    learned = client.set_source_learned_callback.call_args.args[0]
    learned(bad)
    store.async_delay_save.assert_not_called()
    learned(configured or proxy)
    store.async_delay_save.assert_called_once()
    assert store.async_delay_save.call_args.args[0]()["bonded_source"] == (configured or proxy)


def test_scanner_device_lookup_prefers_identity_over_shared_details():
    from bleak.backends.device import BLEDevice
    from custom_components.melitta_barista import _source_for_ble_device

    details = {"source": MOCK_ADDRESS}
    device = BLEDevice(MOCK_ADDRESS, "machine", details)
    a, b = MagicMock(), MagicMock()
    a.ble_device = BLEDevice(MOCK_ADDRESS, "machine", details)
    b.ble_device = device
    a.scanner.source = "11:22:33:44:55:66"
    b.scanner.source = "22:33:44:55:66:77"
    with patch("custom_components.melitta_barista.bluetooth.async_scanner_devices_by_address", return_value=[a, b]):
        assert _source_for_ble_device(None, MOCK_ADDRESS, device) == b.scanner.source
        detached = BLEDevice(MOCK_ADDRESS, "machine", details)
        assert _source_for_ble_device(None, MOCK_ADDRESS, detached) is None


_BASE_MAC = "11:22:33:44:55:66"
_RADIO_MAC = "11:22:33:44:99:88"


@pytest.mark.parametrize("configured", [None, _BASE_MAC, _RADIO_MAC])
@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize("owner", [_BASE_MAC, _RADIO_MAC])
async def test_same_esphome_proxy_changes_scanner_address(hass, mock_entry, configured, late, owner):
    """Match the same node at setup or on a later reconnect without re-pairing (#96)."""
    from custom_components.melitta_barista.const import CONF_BLUETOOTH_SOURCE

    proxy = MockConfigEntry(domain="esphome", unique_id=_BASE_MAC.replace(":", ""))
    proxy.add_to_hass(hass)
    scanner = MockConfigEntry(domain="bluetooth", unique_id=_RADIO_MAC, data={
        "source_domain": "esphome", "source_config_entry_id": proxy.entry_id, "source": _RADIO_MAC,
    })
    if not late:
        scanner.add_to_hass(hass)
    mock_entry.add_to_hass(hass)
    if configured:
        hass.config_entries.async_update_entry(mock_entry, options={CONF_BLUETOOTH_SOURCE: configured})
    client = _mock_client()
    store, bonds = MagicMock(), MagicMock()
    store.async_load = AsyncMock(return_value={"bonded_source": owner})
    bonds.async_load = AsyncMock(return_value=None)
    with (
        patch("custom_components.melitta_barista.Store", side_effect=[store, bonds]),
        patch("custom_components.melitta_barista.MelittaBleClient", return_value=client) as ctor,
        patch("custom_components.melitta_barista._ble_source_available", side_effect=lambda _, s: s == _RADIO_MAC),
        patch("custom_components.melitta_barista.bluetooth.async_register_callback", return_value=lambda: None),
        patch("custom_components.melitta_barista.sommelier_api._async_get_db", new=AsyncMock(return_value=None)),
    ):
        assert await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()
        affinity = ctor.call_args.kwargs["ble_source_affinity"]
        if late:
            scanner.add_to_hass(hass)
        if late:
            client.source_migration_pending = ctor.call_args.kwargs["source_migration_pending"]
            assert affinity == (configured or owner)
            assert client.set_source_available_callback.call_args.args[0](affinity)
        else:
            assert affinity == _RADIO_MAC
            assert not ctor.call_args.kwargs["source_migration_pending"]
        if late and (configured or owner) != owner:
            client.use_proxy_alias.assert_called_once_with(
                _RADIO_MAC, same_owner=True, confirmed=owner == _RADIO_MAC,
            )
        elif owner == _RADIO_MAC:
            client.use_proxy_alias.assert_not_called()
        elif late:
            client.use_proxy_alias.assert_called_once_with(_RADIO_MAC, same_owner=False, confirmed=False)
        else:
            client.use_proxy_alias.assert_called_once_with(_RADIO_MAC, same_owner=True)
        store.async_delay_save.assert_not_called()
        client.set_source_learned_callback.call_args.args[0](_RADIO_MAC)
        assert store.async_delay_save.call_args.args[0]()["bonded_source"] == _RADIO_MAC
        assert mock_entry.options.get(CONF_BLUETOOTH_SOURCE) == configured


@pytest.mark.parametrize("case", ["exact", "other", "active", "conflict", "duplicate", "peer", "unlinked", "offline"])
def test_proxy_alias_requires_unambiguous_identity(hass, case):
    from custom_components.melitta_barista import _resolve_proxy_source

    base = _BASE_MAC if case != "other" else "11:22:33:44:55:64"
    radio = _RADIO_MAC if case != "peer" else MOCK_ADDRESS
    proxy = MockConfigEntry(domain="esphome", unique_id=base,
                            data={} if case == "unlinked" else {"bluetooth_mac_address": radio.lower()})
    proxy.add_to_hass(hass)
    if case in {"conflict", "unlinked"}:
        MockConfigEntry(domain="bluetooth", unique_id="11:22:33:44:55:68", data={
            "source_domain": "esphome", "source_config_entry_id": proxy.entry_id if case == "conflict" else "other",
        }).add_to_hass(hass)
    if case == "duplicate":
        MockConfigEntry(domain="esphome", unique_id=_RADIO_MAC).add_to_hass(hass)
    with patch("custom_components.melitta_barista._ble_source_available", side_effect=lambda _, s: case == "active" or (case != "offline" and s != _BASE_MAC)):
        result = _resolve_proxy_source(hass, MOCK_ADDRESS, _BASE_MAC)
        assert result == (_RADIO_MAC if case == "exact" else _BASE_MAC)
