"""Home Assistant integration for Melitta & Nivona smart coffee machines."""

from __future__ import annotations

import asyncio
import logging
import os.path
import pathlib
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
from functools import partial
from typing import Any

from bleak.exc import BleakError
from homeassistant.components import bluetooth
from homeassistant.components.frontend import (
    async_register_built_in_panel,
    async_remove_panel,
)
from homeassistant.components.http import StaticPathConfig
from homeassistant.components.websocket_api import (
    async_register_command,
    websocket_command,
)
import voluptuous as vol

from time import monotonic as _time_monotonic, perf_counter as _time_perf_counter

from homeassistant.config_entries import ConfigEntry
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.const import (
    CONF_ADDRESS,
    CONF_NAME,
    EVENT_CORE_CONFIG_UPDATE,
    Platform,
)
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .ble_client import MelittaBleClient, UnpairOutcome, scanner_source
from .bond_state import BondState, BondStateMachine
from .favorites import async_get_favorites_store, async_remove_favorites_store
from .favorites_api import async_register_favorites_websocket
from .milk_mode import MILK_MODES, component_shots
from .scanner_reach import observation_timestamp
from .status_editor import StatusEditor, profile_store
# Imported at module level on purpose: HA loads this package in the import
# executor, so the pydantic chain (panel_api → pydantic) is pulled in off
# the event loop. A first-time lazy import inside async_setup_entry trips
# HA's blocking-call detector (issue #34). Module (not symbol) imports keep
# `mock.patch("...sommelier_api._async_get_db")`-style test patches working.
from . import debug_ws, panel_api, picture_api, sommelier_api
from .const import (
    DOMAIN,
    DEFAULT_POLL_INTERVAL,
    PROCESS_MAP, INTENSITY_MAP, AROMA_MAP, TEMPERATURE_MAP, SHOTS_MAP,
    BLEND_MAP, Blend, STANDARD_RECIPE_FIELDS,
    CONF_POLL_INTERVAL,
    CONF_RECONNECT_DELAY,
    CONF_RECONNECT_MAX_DELAY,
    CONF_MAX_CONSECUTIVE_ERRORS,
    CONF_FRAME_TIMEOUT,
    CONF_BLE_CONNECT_TIMEOUT,
    CONF_BLE_DEBUGGER,
    CONF_PAIR_TIMEOUT,
    CONF_RECIPE_RETRIES,
    CONF_INITIAL_CONNECT_DELAY,
    CONF_AUTO_CONFIRM_EASY_CLEAN,
    CONF_AUTO_CONFIRM_PROMPTS,
    CONF_BLUETOOTH_SOURCE,
    BLUETOOTH_SOURCE_AUTO,
    DEFAULT_BLUETOOTH_SOURCE,
    CONF_BRAND,
    CONF_FAMILY_OVERRIDE,
    DEFAULT_BRAND,
    DEFAULT_RECONNECT_DELAY,
    DEFAULT_RECONNECT_MAX_DELAY,
    DEFAULT_MAX_CONSECUTIVE_ERRORS,
    DEFAULT_FRAME_TIMEOUT,
    DEFAULT_BLE_CONNECT_TIMEOUT,
    DEFAULT_PAIR_TIMEOUT,
    DEFAULT_RECIPE_RETRIES,
    DEFAULT_INITIAL_CONNECT_DELAY,
    DEFAULT_AUTO_CONFIRM_PROMPTS,
    CONF_AUTO_SYNC_CLOCK,
    CONF_AUTO_SYNC_DRIFT_MINUTES,
    CONF_AUTO_SYNC_DAILY_TIME,
    CLOCK_SYNC_THROTTLE_HOURS,
    DEFAULT_AUTO_SYNC_CLOCK,
    DEFAULT_AUTO_SYNC_DRIFT_MINUTES,
    DEFAULT_AUTO_SYNC_DAILY_TIME,
    SERVICE_SYNC_CLOCK,
    SCANNER_STARVED_AFTER_SECONDS,
    SOURCE_AFFINITY_LOSS_GRACE_SECONDS,
)

_LOGGER = logging.getLogger("melitta_barista")

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SELECT,
    Platform.NUMBER,
    Platform.SWITCH,
    Platform.TEXT,
    Platform.TIME,
    # Appended LAST on purpose: existing platform tests select a client
    # callback by its registration index, so a new platform may only ever be
    # added at the end of this list.
    Platform.EVENT,
]


@callback
def _async_cleanup_legacy_recipe_buttons(
    hass: HomeAssistant, entry: ConfigEntry, address: str
) -> None:
    """Remove obsolete per-drink buttons without losing current registry entries.

    The legacy suffix could be a number, a recipe name or a custom slug.
    MyCoffee slots may be absent from the live platform until the first handshake.
    """
    registry = er.async_get(hass)
    prefix = f"{address}_brew_"
    removed = 0
    for ent in er.async_entries_for_config_entry(registry, entry.entry_id):
        if ent.domain != "button" or ent.platform != DOMAIN:
            continue
        uid = ent.unique_id or ""
        if not uid.startswith(prefix):
            continue
        suffix = uid.removeprefix(prefix)
        if suffix == "freestyle" or suffix.startswith("mycoffee_slot_"):
            continue
        registry.async_remove(ent.entity_id)
        removed += 1
    if removed:
        _LOGGER.info("Cleaned up %d legacy recipe button entities", removed)


def _async_clock_coordinator_key(entry_id: str) -> str:
    """`hass.data[DOMAIN]` key for the per-entry ClockSyncCoordinator."""
    return f"clock_coordinator_{entry_id}"


def _async_check_clock_migration(
    hass: HomeAssistant, entry: ConfigEntry, address: str,
) -> None:
    """Create a repair issue if legacy clock number entities still exist.

    Versions before 0.52.0 exposed CLOCK / CLOCK_SEND as two writable
    number entities. 0.52.0 replaces them with a single `time` entity
    and a `sync_clock` service. We surface a repair card so users with
    existing automations can update them.
    """
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

    registry = er.async_get(hass)
    legacy_uids = {f"{address}_setting_20", f"{address}_setting_21"}
    if not any(ent.unique_id in legacy_uids for ent in registry.entities.values()):
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        "clock_entity_migration",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="clock_entity_migration",
        learn_more_url="https://github.com/dzerik/melitta-ha-integration/blob/main/CHANGELOG.md#0520",
    )


def _clock_circular_drift(a: int, b: int) -> int:
    """Shortest circular distance between two minutes-of-day values."""
    diff = abs(a - b)
    return min(diff, 1440 - diff)


class ClockSyncCoordinator:
    """Reconnect-throttled + daily auto-sync of the machine RTC.

    Reads setting 20 (current machine clock) to compute drift against
    Home Assistant local time, then writes setting 21 if needed.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        client: MelittaBleClient,
        options: Mapping[str, Any],
    ) -> None:
        self._hass = hass
        self._client = client
        self._opts = options
        self._last_sync: datetime | None = None
        self._unsub_daily = None

    def start(self) -> None:
        """Subscribe to connection callback + register daily timer."""
        from homeassistant.helpers.event import async_track_time_change  # noqa: PLC0415

        self._client.add_connection_callback(self._on_connect)
        daily = str(
            self._opts.get(CONF_AUTO_SYNC_DAILY_TIME, DEFAULT_AUTO_SYNC_DAILY_TIME)
        )
        h_str, m_str = daily.split(":")
        self._unsub_daily = async_track_time_change(
            self._hass,
            self._on_daily_tick,
            hour=int(h_str),
            minute=int(m_str),
            second=0,
        )

    def stop(self) -> None:
        """Tear down listeners. Idempotent."""
        self._client.remove_connection_callback(self._on_connect)
        if self._unsub_daily is not None:
            self._unsub_daily()
            self._unsub_daily = None

    async def _trigger_sync(self, source: str, force: bool = False) -> None:
        """Read drift, optionally write, update `_last_sync`.

        `source` is a free-form tag for logging ("reconnect" / "daily" / "service" / "test").
        `force=True` bypasses both the drift threshold and the reconnect throttle.
        """
        if not self._opts.get(CONF_AUTO_SYNC_CLOCK, DEFAULT_AUTO_SYNC_CLOCK):
            return
        if not self._client.connected:
            return

        if source == "reconnect" and not force and self._last_sync is not None:
            elapsed = dt_util.now() - self._last_sync
            if elapsed < timedelta(hours=CLOCK_SYNC_THROTTLE_HOURS):
                _LOGGER.debug("Clock sync throttled (last %s ago)", elapsed)
                return

        try:
            machine_minutes = await self._client.read_setting(20)
        except Exception:
            _LOGGER.warning("Clock sync: read failed", exc_info=True)
            return
        if machine_minutes is None:
            _LOGGER.debug("Clock sync: machine returned no value")
            return

        now = dt_util.now()
        ha_minutes = now.hour * 60 + now.minute
        threshold = int(
            self._opts.get(
                CONF_AUTO_SYNC_DRIFT_MINUTES, DEFAULT_AUTO_SYNC_DRIFT_MINUTES,
            )
        )
        drift = _clock_circular_drift(int(machine_minutes) % 1440, ha_minutes)

        if drift < threshold and not force:
            _LOGGER.debug(
                "Clock sync skipped (drift=%d < threshold=%d)", drift, threshold,
            )
            self._last_sync = now
            return

        ok = await self._client.write_setting(21, ha_minutes)
        self._last_sync = now
        if ok:
            _LOGGER.info(
                "Clock sync (%s): wrote %02d:%02d (drift was %d min)",
                source, now.hour, now.minute, drift,
            )
        else:
            _LOGGER.warning("Clock sync (%s): write rejected", source)

    @callback
    def _on_connect(self, connected: bool) -> None:
        """Connection callback hook.

        Fired on every BLE connection state transition. We schedule a
        reconnect-source sync only on the rising edge (False→True).
        """
        if not connected:
            return
        self._hass.async_create_task(self._trigger_sync("reconnect", force=False))

    @callback
    def _on_daily_tick(self, _now: datetime) -> None:
        """Scheduled daily tick handler.

        Bypasses throttle and drift threshold (`force=True`) so the
        machine RTC is guaranteed at least one sync per 24 h even if
        the BLE connection has been stable and reconnect throttle has
        suppressed every reconnect sync.
        """
        self._hass.async_create_task(self._trigger_sync("daily", force=True))


PANEL_URL_PATH = "melitta-barista"
PANEL_STATIC_PATH = "/melitta_barista/panel"


async def _async_register_panel(hass: HomeAssistant) -> None:
    """Register one panel when HA starts several machine entries together."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    async with domain_data.setdefault("panel_setup_lock", asyncio.Lock()):
        if domain_data.get("panel_registered"):
            return

        # The HTTP route survives sidebar removal and entry reloads. Remember
        # it separately so a failure in a later step can also be retried.
        if not domain_data.get("panel_static_registered"):
            panel_dir = str(pathlib.Path(__file__).parent / "www")
            await hass.http.async_register_static_paths(
                [StaticPathConfig(PANEL_STATIC_PATH, panel_dir, cache_headers=False)]
            )
            domain_data["panel_static_registered"] = True

        # Read version from HA's cached integration manifest — no blocking
        # filesystem I/O on the event loop. Used to cache-bust the panel's
        # JS module URL on upgrade.
        from homeassistant.loader import async_get_integration  # noqa: PLC0415
        integration = await async_get_integration(hass, DOMAIN)
        version = integration.manifest.get("version", "unknown")

        async_register_built_in_panel(
            hass,
            component_name="custom",
            sidebar_title="Melitta",
            sidebar_icon="mdi:coffee-maker",
            frontend_url_path=PANEL_URL_PATH,
            config={
                "_panel_custom": {
                    "name": "melitta-panel",
                    "module_url": f"{PANEL_STATIC_PATH}/melitta-panel.js?v={version}",
                    "embed_iframe": False,
                    "trust_external": False,
                },
            },
            require_admin=True,
        )
        domain_data["panel_registered"] = True
        _LOGGER.debug("Melitta admin panel registered at /%s", PANEL_URL_PATH)


def _async_unregister_panel(hass: HomeAssistant) -> None:
    """Remove the panel when the last config entry is unloaded."""
    domain_data = hass.data.get(DOMAIN) or {}
    if not domain_data.get("panel_registered"):
        return
    try:
        async_remove_panel(hass, PANEL_URL_PATH)
    except KeyError:
        _LOGGER.debug("Panel %s already removed", PANEL_URL_PATH)
    domain_data.pop("panel_registered", None)


@callback
def _async_register_panel_websocket(hass: HomeAssistant) -> None:
    """Register the panel's bootstrap WS handler.

    Returns the list of melitta_barista config entries the panel can target.
    Per-tab WS handlers will be registered alongside their feature work.
    """
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("panel_ws_registered"):
        return

    @websocket_command(
        {vol.Required("type"): "melitta_barista/entries"}
    )
    @callback
    def _ws_list_entries(hass_, connection, msg):
        entries = [
            {
                "entry_id": entry.entry_id,
                "title": entry.title,
                "address": entry.data.get(CONF_ADDRESS),
                "brand": entry.data.get(CONF_BRAND, DEFAULT_BRAND),
            }
            for entry in hass_.config_entries.async_entries(DOMAIN)
        ]
        panel_api._send_versioned(connection, msg["id"], {"entries": entries})

    async_register_command(hass, _ws_list_entries)
    domain_data["panel_ws_registered"] = True


@callback
def _async_register_sommelier(hass: HomeAssistant) -> None:
    """Register AI Coffee Sommelier WebSocket handlers (once).

    DB initialization is deferred to the first WebSocket call to avoid
    blocking HA setup and to work in test environments without aiosqlite.
    """
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("sommelier_registered"):
        return

    try:
        sommelier_api.async_register_websocket_handlers(hass)
        domain_data["sommelier_registered"] = True
        _LOGGER.debug("AI Coffee Sommelier WS handlers registered")
    except Exception:
        _LOGGER.warning(
            "Could not register AI Coffee Sommelier handlers",
            exc_info=True,
        )


def _norm_ble_source(source: str | None) -> str:
    """Normalize HA Bluetooth scanner source identifiers for comparison."""
    return (source or "").lower().replace(":", "").replace("-", "")


def _ble_device_for_source(
    hass: HomeAssistant, address: str, source: str,
):
    """Return the BLEDevice for ``address`` as seen by one scanner source."""
    target = _norm_ble_source(source)
    try:
        scanner_devices = bluetooth.async_scanner_devices_by_address(
            hass, address, connectable=True,
        )
    except Exception:  # noqa: BLE001 — bluetooth registry may be mid-reload
        return None
    for scanner_device in scanner_devices:
        scanner_source = getattr(scanner_device.scanner, "source", None)
        if _norm_ble_source(scanner_source) == target:
            return scanner_device.ble_device
    return None


def _source_for_ble_device(
    hass: HomeAssistant, address: str, ble_device,
) -> str | None:
    """Prefer the scanner holding this exact device over ambiguous cache entries."""
    if ble_device is None:
        return None
    details = getattr(ble_device, "details", None)
    hinted = scanner_source(details.get("source"), address) if isinstance(details, dict) else None
    try:
        scanner_devices = bluetooth.async_scanner_devices_by_address(
            hass, address, connectable=True,
        )
    except Exception:  # noqa: BLE001
        return hinted
    exact: dict[str, str] = {}
    matches: dict[str, str] = {}
    for item in scanner_devices:
        source = scanner_source(getattr(item.scanner, "source", None), address)
        if source is None:
            continue
        if item.ble_device is ble_device:
            exact[_norm_ble_source(source)] = source
        elif details and getattr(item.ble_device, "details", None) == details:
            matches[_norm_ble_source(source)] = source
    if len(exact) == 1:
        return next(iter(exact.values()))
    if hinted:
        return hinted
    if not exact and len(matches) == 1:
        return next(iter(matches.values()))
    return None


def _ble_source_available(hass: HomeAssistant, source: str) -> bool:
    """Return whether the affinity scanner source is currently registered."""
    try:
        if bluetooth.async_scanner_by_source(hass, source) is not None:
            return True
        target = _norm_ble_source(source)
        return any(
            _norm_ble_source(getattr(scanner, "source", None)) == target
            for scanner in bluetooth.async_current_scanners(hass)
        )
    except Exception:  # noqa: BLE001 — treat registry uncertainty as available
        return True


def _resolve_proxy_source(hass: HomeAssistant, address: str, source: str) -> str:
    """Map a missing ESPHome node MAC to its own Bluetooth radio only (#96).

    Older ESPHome versions reported the node MAC as the scanner source.
    Never infer a bond owner from a MAC offset, name or nearby advertisement.
    """
    target = _norm_ble_source(source)
    if len(target) != 12 or _ble_source_available(hass, source):
        return source

    def macs(*values: object) -> set[str]:
        return {
            mac for value in values if isinstance(value, str)
            and len(mac := _norm_ble_source(value)) == 12
            and all(c in "0123456789abcdef" for c in mac)
        }

    # HA can register the Bluetooth config entry before or after ESPHome
    # publishes bluetooth_mac_address. Independent records must agree.
    radios: dict[str, set[str]] = {}
    for scanner in hass.config_entries.async_entries("bluetooth"):
        data = scanner.data
        owner = data.get("source_config_entry_id") if data.get("source_domain") == "esphome" else None
        radios.setdefault(owner or "", set()).update(macs(scanner.unique_id, data.get("source")))

    matches = []
    for node in hass.config_entries.async_entries("esphome"):
        info = getattr(getattr(node, "runtime_data", None), "device_info", None)
        bases = macs(node.unique_id, getattr(info, "mac_address", None))
        devices = radios.setdefault(node.entry_id, set())
        devices.update(macs(node.data.get("bluetooth_mac_address"), getattr(info, "bluetooth_mac_address", None)))
        if target in bases:
            if len(bases) != 1 or len(devices) != 1:
                return source
            matches.append((node.entry_id, next(iter(devices))))
        devices.update(bases)

    if len(matches) != 1:
        return source
    owner, radio = matches[0]
    if radio == target or any(
        key != owner and (target in devices or radio in devices) for key, devices in radios.items()
    ):
        return source
    candidate = ":".join(radio[i:i + 2] for i in range(0, 12, 2)).upper()
    return candidate if scanner_source(candidate, address) and _ble_source_available(hass, candidate) else source


def _find_proxy_entry_for_address(
    hass: HomeAssistant, address: str, source: str | None = None,
) -> ConfigEntry | None:
    """Locate the ESPHome config entry whose proxy advertised the given peer.

    Tries three matchers, in order, against every BluetoothScannerDevice
    HA knows about for `address`:

    1. Normalised string compare on `scanner.source` vs `entry.unique_id`
       (this is the ESP MAC in the historical / DHCP-discovery path).
    2. Same normalisation against `entry.runtime_data.device_info.mac_address`
       (zeroconf-discovery / re-configured entries can drift from
       unique_id even though their `device_info` is correct).
    3. Compare against the ESPHome entry's primary device row in the
       device registry — `dev_reg.async_get_device({(DOMAIN_ESPHOME, mac)})`
       returns the same device the scanner is registered against, so
       walking up to its `config_entries` set is a last-resort safety net.

    Returns None when running on a local BlueZ adapter or when nothing
    matches — both are legitimate "no proxy to reload" cases.
    """
    try:
        scanner_devices = bluetooth.async_scanner_devices_by_address(
            hass, address, connectable=True,
        )
    except Exception:  # noqa: BLE001 — defensive: bluetooth API may not be ready
        _LOGGER.debug("Bluetooth API not available for scanner lookup", exc_info=True)
        scanner_devices = []

    esphome_entries = hass.config_entries.async_entries("esphome")
    if not esphome_entries:
        _LOGGER.debug("find_proxy_entry: no esphome ConfigEntries at all")
        return None

    # Collect candidate (entry, normalised_keys) pairs once so every scanner
    # iteration is O(entries) not O(entries * lookups).
    #
    # IMPORTANT: ESP32 has separate WiFi and Bluetooth MACs (BT = WiFi + 2),
    # and the scanner.source is the BT MAC, while entry.unique_id is the
    # WiFi MAC. We MUST include device_info.bluetooth_mac_address as a key —
    # otherwise the matcher silently misses every ESPHome proxy.
    candidates: list[tuple[ConfigEntry, set[str]]] = []
    for entry in esphome_entries:
        keys: set[str] = set()
        if entry.unique_id:
            keys.add(_norm_ble_source(entry.unique_id))
        # entry.data may carry CONF_BLUETOOTH_MAC_ADDRESS (persisted at
        # discovery / re-config time) — covers the case where runtime_data
        # isn't ready yet because the ESPHome entry is mid-setup.
        bt_mac_persisted = entry.data.get("bluetooth_mac_address")
        if bt_mac_persisted:
            keys.add(_norm_ble_source(bt_mac_persisted))
        runtime = getattr(entry, "runtime_data", None)
        device_info = getattr(runtime, "device_info", None) if runtime else None
        if device_info is not None:
            for attr in ("bluetooth_mac_address", "mac_address", "name"):
                value = getattr(device_info, attr, None)
                if value:
                    keys.add(_norm_ble_source(value))
        if keys:
            candidates.append((entry, keys))

    if source is not None:
        target_source = _norm_ble_source(source)
        for entry, keys in candidates:
            if target_source in keys:
                _LOGGER.debug(
                    "find_proxy_entry: source affinity %s maps directly to "
                    "ESPHome entry %s", source, entry.entry_id,
                )
                return entry

    if not scanner_devices:
        _LOGGER.debug(
            "find_proxy_entry: no scanners report address %s — "
            "either it's a local adapter setup or HA bluetooth has not "
            "seen the device yet",
            address,
        )
        # Issue #35: in the proxy-wedge state the scanner is starved, so a
        # live sighting is exactly what we DON'T have. An explicit source was
        # already matched against ESPHome metadata above; without affinity we
        # retain the legacy single-proxy fallback.
        if source is None:
            return _fallback_single_proxy_entry(esphome_entries, address)
        return None

    for scanner_device in scanner_devices:
        scanner = scanner_device.scanner
        scanner_source = _norm_ble_source(getattr(scanner, "source", None))
        if not scanner_source:
            continue
        if source is not None and scanner_source != _norm_ble_source(source):
            continue
        for entry, keys in candidates:
            if scanner_source in keys:
                _LOGGER.debug(
                    "find_proxy_entry: matched %s → ESPHome entry %s "
                    "(scanner.source=%s)",
                    address, entry.entry_id, scanner.source,
                )
                return entry
        _LOGGER.debug(
            "find_proxy_entry: scanner source %s did not match any "
            "ESPHome entry keys (tried %d entries)",
            scanner.source, len(candidates),
        )
    # A scanner saw the device but no ESPHome entry matched — most likely a
    # local adapter setup; deliberately NO proxy fallback here, or we would
    # reload an unrelated proxy on local-adapter installations.
    return None


def _entry_is_bt_proxy(entry: ConfigEntry) -> bool:
    """True when a loaded ESPHome entry advertises Bluetooth-proxy capability."""
    runtime = getattr(entry, "runtime_data", None)
    device_info = getattr(runtime, "device_info", None) if runtime else None
    if device_info is None:
        return False
    if getattr(device_info, "bluetooth_proxy_feature_flags", 0):
        return True
    return bool(getattr(device_info, "legacy_bluetooth_proxy_version", 0))


def _fallback_single_proxy_entry(
    esphome_entries: list[ConfigEntry], address: str,
) -> ConfigEntry | None:
    """Pick the only Bluetooth-proxy ESPHome entry when no scanner saw the peer.

    Recovery paths (repair, force-repair, connection-less unpair) previously
    required a live scanner sighting to locate the proxy — impossible in the
    issue-#35 wedge where the proxy forwards no advertisements at all. With
    exactly one proxy entry there is no ambiguity; with several we refuse to
    guess (reloading the wrong proxy would disrupt unrelated devices).
    """
    proxies = [e for e in esphome_entries if _entry_is_bt_proxy(e)]
    if len(proxies) == 1:
        _LOGGER.debug(
            "find_proxy_entry: no live sighting for %s — falling back to "
            "the only Bluetooth-proxy ESPHome entry %s",
            address, proxies[0].entry_id,
        )
        return proxies[0]
    if len(proxies) > 1:
        _LOGGER.debug(
            "find_proxy_entry: %d Bluetooth-proxy entries and no sighting "
            "for %s — ambiguous, not guessing",
            len(proxies), address,
        )
    return None


async def _async_proxy_unpair(
    hass: HomeAssistant, address: str, source: str | None = None,
) -> UnpairOutcome:
    """Request a connection-less bond wipe through an ESPHome proxy.

    ESPHome 2026.5/2026.7 field behavior is unusual but stable: the firmware
    executes UNPAIR, then replies with a message type aioesphomeapi does not
    accept, so the API call times out. That timeout means *request sent, result
    unconfirmed* and must not trigger another destructive fallback.
    """
    proxy_entry = _find_proxy_entry_for_address(hass, address, source)
    if proxy_entry is None:
        _LOGGER.debug("proxy_unpair: no ESPHome proxy entry for %s", address)
        return UnpairOutcome.NOT_SENT
    api = getattr(getattr(proxy_entry, "runtime_data", None), "client", None)
    if api is None or not hasattr(api, "bluetooth_device_unpair"):
        _LOGGER.debug(
            "proxy_unpair: proxy entry %s has no usable API client",
            proxy_entry.entry_id,
        )
        return UnpairOutcome.NOT_SENT
    try:
        response = await api.bluetooth_device_unpair(
            int(address.replace(":", ""), 16), timeout=10.0,
        )
    except Exception as err:  # noqa: BLE001 — request may already have executed
        if isinstance(err, TimeoutError) or "Timeout" in type(err).__name__:
            _LOGGER.info(
                "proxy_unpair: %s timed out after UNPAIR was sent; this is the "
                "known ESPHome response mismatch, so bond removal is recorded "
                "as attempted-unconfirmed and no second unpair will be sent",
                address,
            )
        else:
            _LOGGER.warning(
                "proxy_unpair: request for %s raised %s after dispatch; "
                "treating it as attempted-unconfirmed to avoid a second "
                "destructive request",
                address,
                type(err).__name__,
            )
            _LOGGER.debug("proxy_unpair exception", exc_info=True)
        return UnpairOutcome.ATTEMPTED_UNCONFIRMED

    success = bool(getattr(response, "success", True))
    if success:
        _LOGGER.info(
            "proxy_unpair: connection-less unpair of %s via proxy API — ok",
            address,
        )
        return UnpairOutcome.CONFIRMED

    _LOGGER.warning(
        "proxy_unpair: proxy returned a non-success response for %s after the "
        "destructive request was sent; treating as attempted-unconfirmed",
        address,
    )
    return UnpairOutcome.ATTEMPTED_UNCONFIRMED


async def _async_force_repair(
    hass: HomeAssistant, entry: ConfigEntry,
) -> dict[str, Any]:
    """Full re-pair routine — clears BOTH the ESP-side bond and the HA cache.

    Hard recovery for when soft `_async_repair_pairing` doesn't help: the
    proxy is holding a stale LTK in NVS that the machine refuses, and no
    amount of scanner-evicting on the HA side fixes that. We need to wipe
    the ESP bond table for a real fresh-SMP exchange on the next pair=True.

    Sequence:

    1. Disconnect the Melitta client so it doesn't fight us during the reload.
    2. Find the ESPHome proxy ConfigEntry that owns the scanner for this peer.
    3. If the proxy ships a user-defined `clear_ble_bonds` action (see
       `esphome/ble-proxy-xiao-c6.yaml` reference), call the matching HA
       service so the ESP wipes its NVS bond table.
    4. Reload the ESPHome proxy entry. That unregisters the scanner (evicts
       the cached BLEDevice from `_previous_service_info`) and re-establishes
       the API connection — clean slate on both sides.
    5. Re-arm the Melitta reconnect loop. Next advertisement triggers a
       connect from `pair=False` (fails fast because no bond) then escalates
       to `pair=True`, which now provokes a fresh SMP exchange.

    Returns a result dict with keys:
        ``bond_cleared`` (bool) — did the ESP service actually run?
        ``proxy_reloaded`` (bool) — did we reload the proxy ConfigEntry?
        ``service_name`` (str | None) — the service we tried to call.
        ``service_missing`` (bool) — True if the action isn't wired in
            the user's ESPHome YAML; the abort message tells them how.
    """
    result: dict[str, Any] = {
        "bond_cleared": False,
        "peer_disconnected": False,
        "ble_restarted": False,
        "proxy_reloaded": False,
        "service_name": None,
        "service_missing": False,
    }

    client: MelittaBleClient | None = getattr(entry, "runtime_data", None)
    if client is None:
        _LOGGER.warning("force_repair: no runtime_data on entry %s", entry.entry_id)
        return result

    # Step 1 — quiesce our own client so the reload doesn't race with us.
    try:
        await client.disconnect()
    except Exception:  # noqa: BLE001
        _LOGGER.debug("force_repair: disconnect failed", exc_info=True)

    proxy_entry = _find_proxy_entry_for_address(
        hass, client.address, client.ble_source_affinity,
    )
    if proxy_entry is None:
        _LOGGER.info(
            "force_repair: no ESPHome proxy entry for %s — falling back to "
            "a local disconnect; the reconnect loop will pick up the next "
            "advertisement.",
            client.address,
        )
        client._auto_reconnect = True  # noqa: SLF001
        client._reconnect_event.set()  # noqa: SLF001
        if not client._reconnect_task or client._reconnect_task.done():  # noqa: SLF001
            client._schedule_reconnect()  # noqa: SLF001
        return result

    # Step 2 — build the esphome service name from the proxy device name
    # (ESPHome registers user actions as `esphome.<device-with-dashes-as-underscores>_<action>`).
    device_name: str | None = None
    runtime_data = getattr(proxy_entry, "runtime_data", None)
    if runtime_data is not None:
        device_info = getattr(runtime_data, "device_info", None)
        if device_info is not None:
            device_name = getattr(device_info, "name", None)

    if device_name:
        prefix = device_name.replace("-", "_")
        service_name = f"{prefix}_clear_ble_bonds"
        disconnect_service = f"{prefix}_disconnect_ble_peer"
        result["service_name"] = service_name

        # Step 2a — wipe NVS bond table.
        if hass.services.has_service("esphome", service_name):
            _LOGGER.warning(
                "force_repair: calling esphome.%s to wipe NVS bond table on %s",
                service_name, device_name,
            )
            try:
                await hass.services.async_call(
                    "esphome", service_name, {}, blocking=True,
                )
                result["bond_cleared"] = True
            except Exception:  # noqa: BLE001
                _LOGGER.exception(
                    "force_repair: esphome.%s call raised", service_name,
                )
        else:
            _LOGGER.warning(
                "force_repair: esphome.%s is not registered. Add the "
                "`clear_ble_bonds` action to your ESPHome YAML (see "
                "esphome/ble-proxy-xiao-c6.yaml in the repo) and flash to "
                "make this service available.",
                service_name,
            )
            result["service_missing"] = True

        # Step 2b — surgical GAP disconnect of our peer. Without this the
        # bluetooth_proxy connection slot can stay in `state: ESTABLISHED`
        # after an `auth fail reason=82` rejection from the machine, and
        # every fresh client-side connect request gets "ignored". Calling
        # disconnect_ble_peer drops the half-closed link so the next
        # establish_connection actually opens a new SMP exchange.
        if hass.services.has_service("esphome", disconnect_service):
            _LOGGER.warning(
                "force_repair: calling esphome.%s to drop stuck "
                "ESTABLISHED slot for %s",
                disconnect_service, client.address,
            )
            try:
                await hass.services.async_call(
                    "esphome", disconnect_service,
                    {"peer_mac": client.address}, blocking=True,
                )
                result["peer_disconnected"] = True
            except Exception:  # noqa: BLE001
                _LOGGER.exception(
                    "force_repair: esphome.%s call raised", disconnect_service,
                )

        # Step 2c — restart the proxy's BLE stack (ble.disable → ble.enable).
        # On the ESP32-C6 this is the only remedy short of a reboot for the
        # stale-pending-create-connection controller wedge (status=133 +
        # HCI 0x2043 "Cmd Disallowed" loop, issue #35): it clears controller
        # state that neither bond wiping nor a peer disconnect can touch.
        # Bonds in NVS survive; only live links drop.
        restart_service = f"{prefix}_restart_ble"
        if hass.services.has_service("esphome", restart_service):
            _LOGGER.warning(
                "force_repair: calling esphome.%s to restart the BLE stack "
                "on %s",
                restart_service, device_name,
            )
            try:
                await hass.services.async_call(
                    "esphome", restart_service, {}, blocking=True,
                )
                result["ble_restarted"] = True
            except Exception:  # noqa: BLE001
                _LOGGER.exception(
                    "force_repair: esphome.%s call raised", restart_service,
                )
        else:
            _LOGGER.debug(
                "force_repair: esphome.%s not registered (older proxy YAML "
                "without the restart_ble action) — skipping BLE restart",
                restart_service,
            )

    # Step 3 — reload the proxy entry. Even if bond clearing wasn't done,
    # this evicts the cached BLEDevice and gives the next pair attempt a
    # fresh source/address_type pair.
    hass.async_create_task(
        hass.config_entries.async_reload(proxy_entry.entry_id),
        name=f"melitta_barista_force_repair_{client.address}",
    )
    result["proxy_reloaded"] = True

    # Step 4 — re-arm our own reconnect loop. The reload will tear down
    # _async_update_ble briefly, then re-register on setup; the next
    # advertisement will hit `_reconnect_event.set()` and we'll connect.
    client._auto_reconnect = True  # noqa: SLF001
    client._reconnect_event.set()  # noqa: SLF001
    if not client._reconnect_task or client._reconnect_task.done():  # noqa: SLF001
        client._schedule_reconnect()  # noqa: SLF001

    return result


async def _async_repair_pairing(
    hass: HomeAssistant, entry: ConfigEntry,
) -> bool:
    """Recover a wedged pairing by reloading the ESPHome BLE proxy entry.

    Root cause of the wedge (see docs/PAIRING.md or issue #10): habluetooth
    caches a BLEDevice instance per peer address with a frozen
    `details["source"]` / `details["address_type"]`. After long BLE silence
    the cached source can point at a dead scanner UUID, or the address_type
    can drift after the machine resets its bond — and every reconnect
    handed that stale device. Reloading the ESPHome entry unregisters the
    scanner, which evicts the cached BLEDevice; the next advertisement
    rebuilds it with fresh details.

    Returns True if a proxy entry was found and a reload was scheduled;
    False if there is no proxy entry (local BlueZ adapter) — in that case
    the caller should fall back to disconnect+reconnect.
    """
    client: MelittaBleClient | None = getattr(entry, "runtime_data", None)
    if client is None:
        _LOGGER.warning("repair_pairing: no runtime_data on entry %s", entry.entry_id)
        return False

    proxy_entry = _find_proxy_entry_for_address(
        hass, client.address, client.ble_source_affinity,
    )
    if proxy_entry is None:
        _LOGGER.info(
            "repair_pairing: no ESPHome proxy entry found for %s — "
            "doing a local disconnect+reconnect instead",
            client.address,
        )
        # Local adapter path: a plain disconnect (clearing _paired etc.) and
        # letting the reconnect loop wake up on the next advertisement is
        # the cheapest recovery we have.
        try:
            await client.disconnect()
        except Exception:  # noqa: BLE001
            _LOGGER.debug("disconnect during repair failed", exc_info=True)
        # disconnect() sets _auto_reconnect=False; re-arm so the reconnect
        # loop can take over once an advertisement arrives.
        client._auto_reconnect = True  # noqa: SLF001
        client._reconnect_event.set()  # noqa: SLF001
        if not client._reconnect_task or client._reconnect_task.done():  # noqa: SLF001
            client._schedule_reconnect()  # noqa: SLF001
        return False

    _LOGGER.warning(
        "repair_pairing: reloading ESPHome proxy %s to evict stale BLEDevice for %s",
        proxy_entry.title or proxy_entry.entry_id, client.address,
    )
    # Run the reload as a background task so we don't block whichever
    # context invoked us (reconnect loop, service call, etc.). HA's
    # async_reload itself is safe to call from any event-loop context.
    hass.async_create_task(
        hass.config_entries.async_reload(proxy_entry.entry_id),
        name=f"melitta_barista_repair_{client.address}",
    )
    return True


@callback
def _async_migrate_timer_entities(
    hass: HomeAssistant, entry: ConfigEntry, address: str,
) -> None:
    """Move local preferences from the retired timer controls to their selects."""
    registry = er.async_get(hass)
    replacements = {
        ("switch", f"{address}_switch_12"): "energy_saving",
        ("number", f"{address}_setting_13"): "auto_off_after",
    }
    for old in er.async_entries_for_config_entry(registry, entry.entry_id):
        key = replacements.get((old.domain, old.unique_id))
        if old.platform != DOMAIN or key is None:
            continue
        unique_id = f"{address}_setting_{key}"
        if registry.async_get_entity_id("select", DOMAIN, unique_id) is None:
            object_id = old.entity_id.split(".", 1)[1]
            # Recent HA can regenerate the default ID from its saved naming metadata.
            # Older registries cannot distinguish a custom prefix from the device name.
            regenerate = getattr(registry, "async_regenerate_entity_id", None)
            preserve_id = regenerate is None or regenerate(old) != old.entity_id
            preferences = {
                field: value for field in ("name", "icon", "aliases", "area_id", "labels", "categories")
                if (value := getattr(old, field, None))
            }
            if preserve_id or preferences or old.disabled_by or old.hidden_by or entry.pref_disable_new_entities:
                new = registry.async_get_or_create(
                    "select", DOMAIN, unique_id, config_entry=entry, device_id=old.device_id,
                    suggested_object_id=object_id, disabled_by=old.disabled_by, hidden_by=old.hidden_by,
                )
                if new.disabled_by != old.disabled_by:
                    preferences["disabled_by"] = old.disabled_by
                if preferences:
                    registry.async_update_entity(new.entity_id, **preferences)
        registry.async_remove(old.entity_id)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate config entries forward.

    v1 → v2: introduce ``brand`` field. All pre-existing entries are
    Melitta (the only previously supported brand).

    v2 → v3 (0.77.0): rename two Nivona stat-sensor slugs to align
    with vendor terminology (`warm_milk` → `hot_milk` on 8000 family,
    `lungo` → `coffee` on 1030). The underlying register IDs (and
    therefore the wire reads) are unchanged; only the entity
    ``unique_id`` and slug change, so HA's statistics history follows
    the renames.

    v3.1 → v3.2: move Melitta timer registry customizations to the replacement selects.
    """
    from homeassistant.helpers import entity_registry as er  # noqa: PLC0415

    if entry.version < 2:
        new_data = {**entry.data}
        new_data.setdefault(CONF_BRAND, DEFAULT_BRAND)
        hass.config_entries.async_update_entry(entry, data=new_data, version=2)
        _LOGGER.info(
            "Migrated entry %s to v2 (brand=%s)",
            entry.entry_id, new_data[CONF_BRAND],
        )

    if entry.version < 3:
        # Only Nivona entries carry BrandStatSensor; Melitta uses
        # different sensors and is unaffected by these slug changes.
        if entry.data.get(CONF_BRAND) != DEFAULT_BRAND:
            address: str = entry.data.get(CONF_ADDRESS, "")
            if address:
                # (old_key → new_key) slug renames for BrandStatSensor.
                # Unique-id format is `{address}_stat_{key}` per
                # `sensor.BrandStatSensor.unique_id`.
                renames = {
                    # 8000 family — id 206 is the Hot Milk counter
                    # (the vendor labels it "Heisse Milch"), not Warm.
                    "warm_milk": "hot_milk",
                    # 1030/1040 family — id 201 is the Coffee counter,
                    # not Lungo (vendor labels mismatch our earlier guess).
                    "lungo": "coffee",
                }
                registry = er.async_get(hass)
                for old_key, new_key in renames.items():
                    old_uid = f"{address}_stat_{old_key}"
                    new_uid = f"{address}_stat_{new_key}"
                    eid = registry.async_get_entity_id(
                        "sensor", DOMAIN, old_uid,
                    )
                    if eid is None:
                        continue
                    # If the new unique_id already exists, leave the old
                    # one alone — the user (or a partial prior migration)
                    # already has the renamed entity; renaming on top of
                    # it would collide.
                    if registry.async_get_entity_id(
                        "sensor", DOMAIN, new_uid,
                    ) is not None:
                        _LOGGER.warning(
                            "Skipping stat rename %s → %s on %s: "
                            "target unique_id already exists",
                            old_uid, new_uid, eid,
                        )
                        continue
                    registry.async_update_entity(eid, new_unique_id=new_uid)
                    _LOGGER.info(
                        "Renamed stat sensor unique_id %s → %s (entity %s)",
                        old_uid, new_uid, eid,
                    )

        hass.config_entries.async_update_entry(entry, version=3)
        _LOGGER.info("Migrated entry %s to v3 (stat sensor slug renames)", entry.entry_id)

    if entry.version == 3 and entry.minor_version < 2:
        address = entry.data.get(CONF_ADDRESS, "")
        if address and entry.data.get(CONF_BRAND, DEFAULT_BRAND) == DEFAULT_BRAND:
            _async_migrate_timer_entities(hass, entry, address)
        hass.config_entries.async_update_entry(entry, minor_version=2)

    return True


def _make_capabilities_probe_callback(
    hass: HomeAssistant,
    db: Any,
    client: Any,
    entry_id: str,
) -> Callable[[bool], None]:
    """Build a connection callback that probes + caches capabilities on connect.

    Probing is "static" in P1a — `derive_capabilities` reads the client's
    brand profile + const maps, no new BLE round-trips. The work is dispatched
    via `hass.async_create_task` so the synchronous callback returns fast and
    does not block the existing connection-callbacks fan-out in ble_client.
    """
    from .capabilities import derive_capabilities

    async def _probe_and_save() -> None:
        try:
            cap = derive_capabilities(client)
        except ValueError:
            _LOGGER.debug("capabilities probe skipped: client has no capabilities")
            return
        except Exception:  # noqa: BLE001 — never propagate from a callback
            _LOGGER.exception("capabilities probe failed")
            return
        try:
            await db.async_save_capabilities(entry_id, cap.to_json())
        except Exception:  # noqa: BLE001
            _LOGGER.exception("capabilities save failed for entry %s", entry_id)

    def _on_connect(connected: bool) -> None:
        if not connected:
            return
        hass.async_create_task(_probe_and_save())

    return _on_connect


def _load_narration_strings(
    language: str,
) -> tuple[str, dict[str, str], dict[str, str]]:
    """Import and run the narration asset loader, entirely on the executor.

    Both halves belong off the event loop: `narration` is imported lazily so a
    first-time `import_module` never runs in the loop (issue #34's lesson,
    pinned by `test_heavy_modules_imported_at_module_level`), and the loader
    itself does blocking file I/O. Returns `(resolved_locale, locale_map,
    en_map)`; the locale map is raw, with no English merge, because the
    renderer's overlay guard has to be able to see the gaps.
    """
    from .narration import load_narration_strings  # noqa: PLC0415

    return load_narration_strings(language)


async def _async_preload_narration_sources(
    hass: HomeAssistant, language: str
) -> None:
    """Warm every string source the server-side narration renderer reads.

    Two different asset families, deliberately kept apart:

    * `ui_strings/` — the SERVED machine-domain bundle. The renderer only
      borrows `recipes.name.*` (drink names) and `status.manipulation.*`
      (prompt labels) from it. Preloading also warms the `i18n/get` cache.
    * `narration_strings/` — the UNSERVED sentence assets. No WebSocket
      command exposes them, they are absent from `strings_version` and
      therefore from `contract_fingerprint`; they exist only so the
      integration can render a spoken sentence itself.

    Both are blocking file I/O, and narration is rendered inside a BLE status
    callback that may not block — hence "once, here, on the executor". English
    is preloaded alongside the HA language because the renderer falls back to a
    whole English sentence rather than let one locale gap show up mid-sentence.

    A failure here must never fail setup: it is logged and the three narration
    stashes are simply left as they were (absent on a first run, so the
    renderer returns no sentence and events still fire without a
    `description`; stale-but-honest on a re-run, where `narration_locale`
    still names the language those strings are actually in).
    """
    try:
        await panel_api.async_preload_ui_strings(hass, "en")
        await panel_api.async_preload_ui_strings(hass, language)
        resolved, locale_map, en_map = await hass.async_add_executor_job(
            _load_narration_strings, language
        )
    except Exception:  # noqa: BLE001 — a missing asset must not fail setup
        _LOGGER.warning(
            "Narration string preload failed for language %s; "
            "machine events will fire without a spoken description",
            language,
            exc_info=True,
        )
        return

    domain_data = hass.data.setdefault(DOMAIN, {})
    domain_data["narration_locale"] = resolved
    domain_data["narration_strings"] = locale_map
    domain_data["narration_strings_en"] = en_map
    _LOGGER.debug(
        "Narration strings preloaded: language=%s resolved=%s keys=%d",
        language, resolved, len(locale_map),
    )


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a coffee-machine integration from a config entry."""
    from .brands import get_profile  # noqa: PLC0415


    address: str = entry.data[CONF_ADDRESS]
    device_name: str | None = entry.data.get(CONF_NAME)
    brand_slug: str = entry.data.get(CONF_BRAND, DEFAULT_BRAND)
    opts = entry.options
    try:
        brand = get_profile(brand_slug)
    except KeyError:
        _LOGGER.error("Unknown brand %r in config entry; falling back to %s",
                      brand_slug, DEFAULT_BRAND)
        brand = get_profile(DEFAULT_BRAND)

    _LOGGER.info(
        "Setting up %s for %s (%s)",
        brand.brand_name, device_name or "unknown", address,
    )

    # BLE source affinity state is separate from user options: Automatic is
    # the default, while the last source that completed an encrypted handshake
    # is persisted as runtime bond metadata. A manual option overrides it but
    # only a successful handshake changes the stored bond owner.
    source_store: Store = Store(hass, 1, f"{DOMAIN}_ble_source_{entry.entry_id}")
    loaded_source_state = await source_store.async_load()
    source_state = (
        dict(loaded_source_state) if isinstance(loaded_source_state, dict) else {}
    )
    stored_source = scanner_source(source_state.get("bonded_source"), address)
    if source_state.get("bonded_source") and stored_source is None:
        _LOGGER.warning("Ignoring invalid saved Bluetooth adapter for %s", address)
    configured_source = opts.get(CONF_BLUETOOTH_SOURCE, DEFAULT_BLUETOOTH_SOURCE)
    if scanner_source(configured_source, address) is None:
        configured_source = BLUETOOTH_SOURCE_AUTO
    original_source = stored_source if configured_source == BLUETOOTH_SOURCE_AUTO else configured_source
    original_owner = stored_source
    if stored_source:
        stored_source = _resolve_proxy_source(hass, address, stored_source)
    if configured_source != BLUETOOTH_SOURCE_AUTO:
        configured_source = _resolve_proxy_source(hass, address, configured_source)
    source_affinity = (
        configured_source
        if configured_source != BLUETOOTH_SOURCE_AUTO
        else stored_source
    )
    source_migration_pending = (
        configured_source != BLUETOOTH_SOURCE_AUTO
        and _norm_ble_source(configured_source) != _norm_ble_source(stored_source)
    )

    # Upgrade bootstrap: an existing BlueZ ``Paired`` record is only a hint.
    # BlueZ keeps that flag indefinitely, so persisting it as the bond owner
    # before a Melitta encrypted handshake can pin an upgraded install to a
    # stale local adapter. The hint is tried for the first cycle only and is
    # promoted to real affinity exclusively by _on_source_learned after a
    # successful handshake. AUTH failure drops it back to Automatic.
    source_hint: str | None = None
    if source_affinity is None and configured_source == BLUETOOTH_SOURCE_AUTO:
        try:
            from .ble_agent import async_get_paired_adapter_source  # noqa: PLC0415

            source_hint = await asyncio.wait_for(
                async_get_paired_adapter_source(address), timeout=10.0,
            )
        except asyncio.TimeoutError:
            _LOGGER.warning(
                "Timed out after 10s while checking BlueZ bond source for %s; "
                "continuing in Automatic mode",
                address,
            )
            source_hint = None
        except Exception:  # noqa: BLE001 — D-Bus is optional
            source_hint = None

    source_hint = scanner_source(source_hint, address)

    # Resolve an initial BLEDevice from proven affinity or the one-shot BlueZ
    # hint when known. Unlike async_ble_device_from_address(), the hinted path
    # asks for one specific scanner instead of the nearest available adapter.
    ble_device = None
    ble_device_source: str | None = None
    try:
        preferred_source = source_affinity or source_hint
        if preferred_source is not None:
            ble_device = _ble_device_for_source(hass, address, preferred_source)
            ble_device_source = preferred_source if ble_device is not None else None
            if ble_device is None and source_affinity is None:
                # A stale/unavailable BlueZ record is not an affinity gate. If
                # its scanner cannot currently provide the device, abandon the
                # hint immediately and let Automatic choose a visible source.
                source_hint = None
        if ble_device is None and source_affinity is None and source_hint is None:
            ble_device = bluetooth.async_ble_device_from_address(
                hass, address.upper(), connectable=True
            )
            if ble_device is None:
                ble_device = bluetooth.async_ble_device_from_address(
                    hass, address, connectable=True
                )
            ble_device_source = _source_for_ble_device(hass, address, ble_device)
        _LOGGER.debug(
            "Initial BLEDevice from cache: %s (source=%s, affinity=%s, hint=%s)",
            ble_device, ble_device_source, source_affinity, source_hint,
        )
    except (AttributeError, ValueError):
        _LOGGER.debug("Could not get BLEDevice from cache", exc_info=True)

    client = MelittaBleClient(
        address,
        device_name=device_name,
        ble_device=ble_device,
        ble_device_source=ble_device_source,
        ble_source_affinity=source_affinity,
        ble_source_hint=source_hint,
        source_migration_pending=source_migration_pending,
        poll_interval=opts.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL),
        ble_connect_timeout=opts.get(CONF_BLE_CONNECT_TIMEOUT, DEFAULT_BLE_CONNECT_TIMEOUT),
        frame_timeout=opts.get(CONF_FRAME_TIMEOUT, DEFAULT_FRAME_TIMEOUT),
        max_consecutive_errors=opts.get(CONF_MAX_CONSECUTIVE_ERRORS, DEFAULT_MAX_CONSECUTIVE_ERRORS),
        reconnect_delay=opts.get(CONF_RECONNECT_DELAY, DEFAULT_RECONNECT_DELAY),
        reconnect_max_delay=opts.get(CONF_RECONNECT_MAX_DELAY, DEFAULT_RECONNECT_MAX_DELAY),
        recipe_retries=opts.get(CONF_RECIPE_RETRIES, DEFAULT_RECIPE_RETRIES),
        auto_confirm_easy_clean=opts.get(CONF_AUTO_CONFIRM_EASY_CLEAN, False),
        auto_confirm_prompts=opts.get(
            CONF_AUTO_CONFIRM_PROMPTS, DEFAULT_AUTO_CONFIRM_PROMPTS,
        ),
        brand=brand,
        family_override=(opts.get(CONF_FAMILY_OVERRIDE) or None),
    )

    if (
        source_affinity and _norm_ble_source(source_affinity) != _norm_ble_source(original_owner)
        and (source_affinity != original_source or stored_source != original_owner and not source_migration_pending)
    ):
        client.use_proxy_alias(source_affinity, same_owner=not source_migration_pending)

    # Register bluetooth callback to keep BLEDevice reference fresh.
    try:

        @callback
        def _async_update_ble(service_info, change) -> None:
            """Update BLEDevice when new advertisement arrives."""
            stamp = observation_timestamp(service_info.time)
            client.set_ble_device(
                service_info.device, source=service_info.source,
                advertisement=stamp is not None, observed_at=stamp,
            )

        entry.async_on_unload(
            bluetooth.async_register_callback(
                hass,
                _async_update_ble,
                {"address": address},
                bluetooth.BluetoothScanningMode.ACTIVE,
            )
        )

        @callback
        def _async_observe_passive(service_info, change) -> None:
            """Record advertisement-only scanners without adopting their BLEDevice."""
            if not service_info.connectable:
                stamp = observation_timestamp(service_info.time)
                if stamp is not None:
                    client.record_ble_sighting(service_info.source, stamp)

        entry.async_on_unload(
            bluetooth.async_register_callback(
                hass, _async_observe_passive, {"address": address, "connectable": False},
                bluetooth.BluetoothScanningMode.PASSIVE,
            )
        )
        _LOGGER.debug("Bluetooth callback registered for %s", address)
    except (AttributeError, ValueError, KeyError):
        _LOGGER.warning(
            "Could not register bluetooth callback for %s, "
            "BLEDevice updates from advertisements won't work",
            address,
            exc_info=True,
        )

    # UI Contract §3.10: user-supplied brand-logo detection. The integration
    # never ships or distributes brand logos; it only reports whether the
    # user placed their own file at <config>/www/melitta_barista/<brand>.png
    # (served by HA as /local/melitta_barista/<brand>.png). Checked once per
    # entry setup in the executor (never blocking the event loop) and cached
    # on the client for the sync contract builder — adding or removing the
    # file takes effect on the next entry reload. Missing dir/file = None.
    logo_path = hass.config.path(
        "www", "melitta_barista", f"{brand.brand_slug}.png"
    )
    try:
        logo_exists = await hass.async_add_executor_job(os.path.isfile, logo_path)
    except OSError:  # defensive: unreadable config dir must never fail setup
        logo_exists = False
    client.brand_logo_url = (
        f"/local/melitta_barista/{brand.brand_slug}.png" if logo_exists else None
    )

    # UI Contract §5.1 single-source rule: the integration version is a
    # contract-fingerprint input with two independent sync call sites
    # (connection-sensor bridge attributes and the WS document builder).
    # Resolve the manifest version ONCE here — async, via the loader's
    # cached manifest, no event-loop-blocking file read — and stash it on
    # the client so both sites read the byte-identical string. It also
    # feeds the contract document's `strings_version` field (§6.3.2).
    from homeassistant.loader import async_get_integration  # noqa: PLC0415

    integration = await async_get_integration(hass, DOMAIN)
    client.integration_version = integration.manifest.get("version", "unknown")
    # UI Contract §9.2.2 (v3): stash the same manifest version domain-wide
    # as `strings_version` for the machine-independent WS lane (`i18n/get`
    # and `vocab/get`). Resolved ONCE here, before WS registration below,
    # so both sync/async handlers read the stash and no client can ever
    # cache vocab or strings under an unresolved version — the lazy
    # per-request resolution inside i18n/get was removed (§5.1
    # single-source precedent).
    hass.data.setdefault(DOMAIN, {})["ui_strings_version"] = (
        client.integration_version
    )

    # Server-side narration (§2.7/§4.7): warm the string caches for the HA
    # language once, here, while we are still allowed to block on an executor
    # — the `event` entity renders its sentence from a BLE status callback.
    # Deliberately AFTER the `ui_strings_version` stash above (which must stay
    # the first thing resolved, before WS registration) and before the
    # platform forward, so the `event` platform finds warm caches.
    preloaded_language = hass.config.language or "en"
    await _async_preload_narration_sources(hass, preloaded_language)

    async def _async_language_changed(_event: Any) -> None:
        """Re-preload when the HA language changes without a restart.

        The event's payload is not dependable — a core-config change carries
        the changed kwargs, but startup fires it bare — so read
        `hass.config.language` and compare it ourselves. That makes the far
        more common changes (units, location, currency, time zone) free.
        """
        nonlocal preloaded_language
        language = hass.config.language or "en"
        if language == preloaded_language:
            return
        preloaded_language = language
        await _async_preload_narration_sources(hass, language)

    entry.async_on_unload(
        hass.bus.async_listen(EVENT_CORE_CONFIG_UPDATE, _async_language_changed)
    )

    if brand.brand_slug == "nivona":
        client.status_editor = StatusEditor(hass, entry, client)
        await client.status_editor.load()
    favorites = await async_get_favorites_store(hass, entry.entry_id)
    async_register_favorites_websocket(hass)
    entry.runtime_data = client

    @callback
    def _refresh_favorites(connected: bool) -> None:
        """Resend the favorites: their availability depends on the model."""
        if connected:
            favorites.async_notify()

    # Open subscriptions outlive a reload, so they learn about the new client
    # now and about its model once the handshake has reported it.
    if brand.brand_slug == "nivona":
        client.add_mycoffee_callback(favorites.async_notify)
        entry.async_on_unload(lambda: client.remove_mycoffee_callback(favorites.async_notify))
    client.add_connection_callback(_refresh_favorites)
    entry.async_on_unload(
        lambda: client.remove_connection_callback(_refresh_favorites)
    )
    favorites.async_notify()

    source_issue_id = f"ble_source_unavailable_{address}"
    migration_issue_id = f"ble_source_migration_{address}"
    source_missing_since: float | None = None

    if source_migration_pending and source_affinity:
        ir.async_create_issue(
            hass, DOMAIN, migration_issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="ble_source_migration_pending",
            translation_placeholders={
                "address": address,
                "source": source_affinity,
            },
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, migration_issue_id)

    def _on_source_learned(source: str) -> None:
        """Persist the central that completed an encrypted handshake."""
        if scanner_source(source, address) is None:
            return
        source_state["bonded_source"] = source
        source_store.async_delay_save(lambda: dict(source_state), 1.0)
        ir.async_delete_issue(hass, DOMAIN, source_issue_id)
        ir.async_delete_issue(hass, DOMAIN, migration_issue_id)
        _LOGGER.info("Persisted BLE bond source %s for %s", source, address)

    client.set_source_learned_callback(_on_source_learned)
    entry.async_on_unload(lambda: client.set_source_learned_callback(None))

    def _source_available(source: str) -> bool:
        """Gate reconnects to the proven central and surface safe migration UX."""
        nonlocal source_missing_since
        # Either side of a manual selection can be an alias. Reconcile
        # both even if the configured radio has already registered.
        resolved = _resolve_proxy_source(hass, address, source)
        owner = source_state.get("bonded_source")
        same_owner = False
        if client.source_migration_pending and scanner_source(owner, address):
            same_owner = _norm_ble_source(_resolve_proxy_source(hass, address, owner)) == _norm_ble_source(resolved)
        if resolved != source or same_owner:
            client.use_proxy_alias(
                resolved, same_owner=same_owner,
                confirmed=_norm_ble_source(scanner_source(owner, address)) == _norm_ble_source(resolved),
            )
            if same_owner:
                ir.async_delete_issue(hass, DOMAIN, migration_issue_id)
            source = resolved
        available = _ble_source_available(hass, source)
        if available:
            source_missing_since = None
            ir.async_delete_issue(hass, DOMAIN, source_issue_id)
            return True

        # Only call this a source-loss problem when the coffee machine is
        # demonstrably visible through another connectable scanner. If the
        # machine itself is powered off, there is nothing to migrate.
        visible_elsewhere = False
        try:
            target = _norm_ble_source(source)
            for scanner_device in bluetooth.async_scanner_devices_by_address(
                hass, address, connectable=True,
            ):
                seen_source = getattr(scanner_device.scanner, "source", None)
                if seen_source and _norm_ble_source(seen_source) != target:
                    visible_elsewhere = True
                    break
        except Exception:  # noqa: BLE001
            pass

        if visible_elsewhere:
            now = _time_monotonic()
            if source_missing_since is None:
                source_missing_since = now
            elif now - source_missing_since >= SOURCE_AFFINITY_LOSS_GRACE_SECONDS:
                ir.async_create_issue(
                    hass, DOMAIN, source_issue_id,
                    is_fixable=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key="ble_source_unavailable",
                    translation_placeholders={
                        "address": address,
                        "source": source,
                    },
                )
        else:
            source_missing_since = None
        return False

    client.set_source_available_callback(_source_available)
    entry.async_on_unload(lambda: client.set_source_available_callback(None))

    # P1a — start a one-shot capabilities probe on first successful handshake.
    # Eagerly initialize sommelier_db so the probe-on-connect callback
    # actually registers (was lazy-init via WS in P1a, leaving the
    # callback silently no-op'd on fresh setups).
    sommelier_db = await sommelier_api._async_get_db(hass)
    if sommelier_db is not None:
        client.add_connection_callback(
            _make_capabilities_probe_callback(hass, sommelier_db, client, entry.entry_id)
        )

    # Bond-health state machine (0.88): persisted across restarts, wired to
    # a repair issue + HA event so a destroyed/mismatched bond is loud and
    # actionable instead of an invisible reconnect loop.
    bond_store: Store = Store(hass, 1, f"{DOMAIN}_bond_{entry.entry_id}")
    bond_initial = await bond_store.async_load()
    bond_issue_id = f"bond_reset_required_{address}"

    @callback
    def _on_bond_change(machine: BondStateMachine, event: dict) -> None:
        bond_store.async_delay_save(machine.as_dict, 5.0)
        if event.get("event") == "bond_destroyed":
            hass.bus.async_fire(
                f"{DOMAIN}_bond_destroyed",
                {
                    "address": address,
                    "op": event.get("op"),
                    "trigger": event.get("trigger"),
                },
            )
        if machine.state in (BondState.MISMATCH, BondState.PAIRING_REQUIRED):
            ir.async_create_issue(
                hass, DOMAIN, bond_issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="bond_reset_required",
                translation_placeholders={"address": address},
                learn_more_url=(
                    "https://github.com/dzerik/melitta-barista-ha/issues/10"
                ),
            )
        elif machine.state is BondState.TRUSTED:
            ir.async_delete_issue(hass, DOMAIN, bond_issue_id)

    client.bond = BondStateMachine(
        initial=bond_initial, on_change=_on_bond_change,
    )

    # Wire the recovery callback so the reconnect loop can reload the
    # ESPHome proxy entry after N consecutive failed connect()s. The
    # threshold itself lives on the client (configurable via Options).
    pairing_issue_id = f"pairing_wedged_{address}"
    recovery_attempt_times: list[float] = []

    def _trigger_repair() -> None:
        """Escalate a connect-failure threshold crossing to repair UX.

        Raises the ``pairing_wedged`` repair card and (bond state and
        circuit breaker permitting) reloads the ESPHome proxy entry.

        Power-off suppression (issue #10, svillar): when the failure
        episode is timeout/link-only AND the device is off the air, the
        machine was almost certainly just switched off — BOTH the card and
        the proxy reload are skipped. The reload is skipped deliberately:
        reloading a proxy because the machine is powered off cannot help
        and only drops every other BLE device on that proxy. Bond logic is
        untouched — timeout/link failures never feed bond destruction
        anyway, and the suppression consumes presence data only for this
        non-destructive decision (habluetooth presence is a TTL cache and
        must never gate destructive paths — 0.86.x lessons).
        """
        if client.source_migration_pending:
            _LOGGER.info(
                "Skipping automatic pairing repair for %s: a deliberate BLE "
                "source migration is pending; waiting for pairing mode",
                address,
            )
            return
        if client.episode_looks_like_power_off():
            _LOGGER.debug(
                "Suppressing pairing_wedged repair for %s: failure episode "
                "is timeout/link-only and the device is off the air — "
                "evening power-off pattern, not a wedge (issue #10)",
                address,
            )
            return
        # Surface a Repair card so the user knows we hit the wedge even if
        # the auto-recovery (proxy reload) succeeds — gives them a chance
        # to flag the issue / share logs.
        ir.async_create_issue(
            hass, DOMAIN, pairing_issue_id,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key="pairing_wedged",
            translation_placeholders={"address": address},
            learn_more_url=(
                "https://github.com/dzerik/melitta-barista-ha/issues/10"
            ),
        )
        # Auth-class wedges (bond mismatch) cannot be fixed by a proxy
        # reload — the broken half lives on the machine. Reloading would
        # only drop every other BLE device on that proxy (0.88 audit).
        if (
            client.ble_source_affinity is not None
            and client.bond.state in (BondState.MISMATCH, BondState.PAIRING_REQUIRED)
        ):
            _LOGGER.warning(
                "Skipping proxy reload for %s: failure is auth-class on the "
                "proven bond owner (bond state %s); re-pair the machine "
                "instead — see the repair issue",
                address, client.bond.state.value,
            )
            return
        # Limit automatic recoveries, including local reconnects, to three per hour.
        now = _time_monotonic()
        recovery_attempt_times[:] = [
            t for t in recovery_attempt_times if now - t < 3600
        ]
        if len(recovery_attempt_times) >= 3:
            proxy = _find_proxy_entry_for_address(hass, address, client.ble_source_affinity)
            action = "ESPHome proxy entry reload" if proxy is not None else "local BLE reconnect"
            _LOGGER.warning(
                "Skipping %s for %s: 3 automatic recovery attempts in the last hour",
                action, address,
            )
            return
        recovery_attempt_times.append(now)
        hass.async_create_task(
            _async_repair_pairing(hass, entry),
            name=f"melitta_barista_repair_trigger_{address}",
        )

    client.set_repair_callback(_trigger_repair)
    entry.async_on_unload(lambda: client.set_repair_callback(None))

    # Presence gate (issue #12): tell the reconnect loop whether the device is
    # actually advertising. A powered-off machine is "not present" and must
    # not escalate to a pairing_wedged repair — only a still-advertising but
    # unconnectable device is a genuine wedge.
    def _is_present() -> bool:
        try:
            affinity = client.ble_source_affinity
            if affinity is not None:
                # Presence on another scanner must not authorize a bonded
                # connection path. Pull the current BLEDevice directly from the
                # affinity scanner's cache; HA Bluetooth callbacks suppress
                # duplicate advertisements and are not guaranteed to deliver
                # every seeing scanner independently.
                affinity_device = _ble_device_for_source(hass, address, affinity)
                if affinity_device is None:
                    return False
                client.set_ble_device(affinity_device, source=affinity, advertisement=False)
                return True
            return bluetooth.async_address_present(hass, address, connectable=True)
        except Exception:  # noqa: BLE001 — never let a presence check break reconnect
            # If presence can't be determined, fall back to "present" so the
            # original (pre-#12) wedge behaviour is preserved.
            return True

    client.set_presence_callback(_is_present)
    entry.async_on_unload(lambda: client.set_presence_callback(None))

    # Connection-less bond wipe (issue #35): lets _try_unpair clear a stale
    # bond through the proxy API even when no BLEDevice is cached — the
    # exact state a wedged proxy produces.
    async def _proxy_unpair() -> UnpairOutcome:
        return await _async_proxy_unpair(
            hass, address, client.ble_source_affinity,
        )

    client.set_unpair_callback(_proxy_unpair)
    entry.async_on_unload(lambda: client.set_unpair_callback(None))

    # Scanner-health override for the presence gate (issue #35): "absent"
    # cannot be trusted when a connectable scanner has detected NOTHING for
    # minutes — a wedged proxy stops forwarding every advertisement, which
    # is indistinguishable from "machine off" by presence alone.
    def _is_scanner_starved() -> bool:
        try:
            affinity = client.ble_source_affinity
            if affinity is not None:
                scanner = bluetooth.async_scanner_by_source(hass, affinity)
                scanners = [scanner] if scanner is not None else []
            else:
                scanners = bluetooth.async_current_scanners(hass)
        except Exception:  # noqa: BLE001 — never let a health check break reconnect
            return False
        saw_quiet_scanner = False
        for scanner in scanners:
            if not getattr(scanner, "connectable", False):
                continue
            try:
                quiet_for = scanner.time_since_last_detection()
            except Exception:  # noqa: BLE001 — incomplete scanner health data
                return False
            if quiet_for <= SCANNER_STARVED_AFTER_SECONDS:
                return False
            saw_quiet_scanner = True
        return saw_quiet_scanner

    client.set_scanner_starved_callback(_is_scanner_starved)
    entry.async_on_unload(lambda: client.set_scanner_starved_callback(None))

    # Track disconnects for repair issue (connection instability warning)
    disconnect_times: list[float] = []
    max_disconnects_per_hour = 5
    issue_id = f"connection_unstable_{address}"

    @callback
    def _track_connection(connected: bool) -> None:
        if connected:
            # Clear repair issues on successful reconnect — both the
            # disconnect-storm warning and the stuck-pairing warning.
            ir.async_delete_issue(hass, DOMAIN, issue_id)
            ir.async_delete_issue(hass, DOMAIN, pairing_issue_id)
            return
        disconnect_times.append(_time_monotonic())
        # Keep only last hour
        cutoff = _time_monotonic() - 3600
        disconnect_times[:] = [t for t in disconnect_times if t > cutoff]
        if len(disconnect_times) >= max_disconnects_per_hour:
            ir.async_create_issue(
                hass, DOMAIN, issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="connection_unstable",
                translation_placeholders={"count": str(len(disconnect_times))},
            )

    client.add_connection_callback(_track_connection)
    entry.async_on_unload(
        lambda: client.remove_connection_callback(_track_connection)
    )

    # Setup-phase timing diagnostics (DEBUG level — enable
    # `logger.melitta_barista: debug` in HA to see them).
    _t_setup_start = _time_perf_counter()

    # Clean up legacy per-recipe button entities (v0.5.x → v0.6.0 migration)
    _t0 = _time_perf_counter()
    _async_cleanup_legacy_recipe_buttons(hass, entry, address)
    _LOGGER.debug("[TIMING] %s cleanup_legacy: %.0fms", address, (_time_perf_counter() - _t0) * 1000)
    _async_check_clock_migration(hass, entry, address)

    clock_coord = ClockSyncCoordinator(hass, client, entry.options)
    clock_coord.start()
    entry.async_on_unload(clock_coord.stop)
    hass.data.setdefault(DOMAIN, {})[
        _async_clock_coordinator_key(entry.entry_id)
    ] = clock_coord

    _t0 = _time_perf_counter()
    from ._stat_history import STAT_HISTORY_KEY, StatisticHistory

    history = StatisticHistory(hass, entry.entry_id, brand.brand_slug)
    await history.load()
    override = entry.options.get(CONF_FAMILY_OVERRIDE)
    if override and history.family and history.family != override:
        history.select_profile(override, ())
    hass.data.setdefault(STAT_HISTORY_KEY, {})[entry.entry_id] = history

    @callback
    def remember_machine(connected: bool) -> None:
        if connected:
            history.bind_model(client)
            history.record_identity(client)

    client.add_connection_callback(remember_machine)
    entry.async_on_unload(lambda: client.remove_connection_callback(remember_machine))
    remember_machine(client.connected)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _LOGGER.debug(
        "[TIMING] %s forward_entry_setups: %.0fms",
        address, (_time_perf_counter() - _t0) * 1000,
    )

    # Register freestyle service (once per integration)
    _t0 = _time_perf_counter()
    _async_register_services(hass)
    _LOGGER.debug("[TIMING] %s register_services: %.0fms", address, (_time_perf_counter() - _t0) * 1000)

    # Register AI Coffee Sommelier WebSocket handlers (DB init is lazy on first call)
    _t0 = _time_perf_counter()
    _async_register_sommelier(hass)
    _LOGGER.debug("[TIMING] %s register_sommelier: %.0fms", address, (_time_perf_counter() - _t0) * 1000)

    # Register admin panel (sidebar entry + static assets) and its bootstrap
    # WS handler. Both are idempotent — repeat calls when a second config
    # entry is added do nothing.
    _t0 = _time_perf_counter()
    _async_register_panel_websocket(hass)
    panel_api.async_register_panel_websocket(hass)
    await _async_register_panel(hass)
    _LOGGER.debug("[TIMING] %s register_panel: %.0fms", address, (_time_perf_counter() - _t0) * 1000)

    listener = partial(_async_update_listener, configured=_runtime_configuration(entry))
    entry.async_on_unload(entry.add_update_listener(listener))

    # Connect in a *background* task so HA's startup doesn't wait for our
    # infinite reconnect loop to finish. async_create_task tracks tasks in
    # hass._tasks and blocks the transition to "running" state until they
    # complete — using it for a never-returning loop produces "Setup of
    # domain X is taking over N minutes" warnings and delays HA startup.
    # See: https://developers.home-assistant.io/docs/asyncio_blocking_operations/
    connect_task = hass.async_create_background_task(
        _async_connect_and_poll(
            client,
            poll_interval=opts.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL),
            initial_delay=opts.get(CONF_INITIAL_CONNECT_DELAY, DEFAULT_INITIAL_CONNECT_DELAY),
            reconnect_delay=opts.get(CONF_RECONNECT_DELAY, DEFAULT_RECONNECT_DELAY),
            reconnect_max_delay=opts.get(CONF_RECONNECT_MAX_DELAY, DEFAULT_RECONNECT_MAX_DELAY),
        ),
        f"melitta_barista_connect_{address}",
    )

    @callback
    def _cancel_connect_task() -> None:
        if not connect_task.done():
            connect_task.cancel()

    entry.async_on_unload(_cancel_connect_task)
    _LOGGER.debug(
        "[TIMING] %s async_setup_entry TOTAL: %.0fms",
        address, (_time_perf_counter() - _t_setup_start) * 1000,
    )
    _LOGGER.info("Setup complete for %s, connecting in background", address)

    return True


async def _async_connect_and_poll(
    client: MelittaBleClient,
    *,
    poll_interval: float = DEFAULT_POLL_INTERVAL,
    initial_delay: float = DEFAULT_INITIAL_CONNECT_DELAY,
    reconnect_delay: float = DEFAULT_RECONNECT_DELAY,
    reconnect_max_delay: float = DEFAULT_RECONNECT_MAX_DELAY,
) -> None:
    """Connect to the machine in background -- does not block setup.

    Retries with exponential backoff if initial connection fails.
    Can be woken up early by BLE advertisement via client._reconnect_event.

    Failed attempts count toward the pairing-wedge repair threshold via
    ``client._note_connect_failure`` — before issue #35 only the post-
    disconnect ``_reconnect_loop`` counted, so a machine that never
    connected after setup looped here forever without ever escalating.
    The same presence gate as the reconnect loop applies (issue #12
    parity). A silent scanner can trigger a probe during initial pairing.
    """
    delay = reconnect_delay

    # Wait for the machine to release any prior BLE connection (e.g. from pairing)
    await asyncio.sleep(initial_delay)

    # Announce this loop to the client so set_ble_device wakes it instead of
    # spawning _reconnect_loop alongside — two concurrent ladders double the
    # failure counting and the destructive rungs (0.87.2 audit).
    client._external_loop_active = True  # noqa: SLF001
    try:
        while True:
            attempted = False
            connect_ok = False
            try:
                if client._should_attempt_connect():  # noqa: SLF001
                    attempted = True
                    _LOGGER.debug("Background connect starting for %s", client.address)
                    connect_ok = await client.connect()
                    if connect_ok:
                        _LOGGER.info("Connected to %s, starting polling", client.address)
                        client.start_polling(interval=poll_interval)
                        return
            except (BleakError, OSError, asyncio.TimeoutError):
                _LOGGER.debug(
                    "Connection error for %s, retrying in %.0fs",
                    client.address, delay, exc_info=True,
                )
            except Exception:
                _LOGGER.exception(
                    "Unexpected error connecting to %s, retrying in %.0fs",
                    client.address, delay,
                )
            if attempted and not connect_ok:
                client._note_connect_failure()  # noqa: SLF001
                if client.waiting_for_machine or client.bond.state is BondState.PAIRING_REQUIRED:
                    delay = reconnect_max_delay
                log = _LOGGER.debug if client.waiting_for_machine else _LOGGER.warning
                log("Connection to %s failed, retrying in %.0fs", client.address, delay)
            # Serve the backoff; advertisement wake-ups are honored only
            # outside a failure episode (see MelittaBleClient._wait_backoff).
            if await client._wait_backoff(delay):  # noqa: SLF001
                _LOGGER.debug("Initial connect woken up early (BLE advertisement)")
                delay = reconnect_delay
            delay = min(delay * 2, reconnect_max_delay)
    finally:
        client._external_loop_active = False  # noqa: SLF001


SERVICE_BREW_FREESTYLE = "brew_freestyle"
SERVICE_BREW_DIRECTKEY = "brew_directkey"
SERVICE_SAVE_DIRECTKEY = "save_directkey"
SERVICE_RESET_RECIPE = "reset_recipe"
SERVICE_SAVE_RECIPE = "save_recipe"
SERVICE_CONFIRM_PROMPT = "confirm_prompt"
SERVICE_WRITE_RECIPE_PARAM = "nivona_write_recipe_param"
SERVICE_WRITE_MYCOFFEE_PARAM = "nivona_write_mycoffee_param"
SERVICE_REPAIR_CONNECTION = "repair_connection"
SERVICE_REFRESH_RECIPES = "refresh_recipes"

_NIVONA_PARAM_KEYS = [
    "strength", "profile", "two_cups", "temperature",
    "coffee_temperature", "water_temperature", "milk_temperature",
    "milk_foam_temperature", "overall_temperature",
    "coffee_amount", "water_amount", "milk_amount", "milk_foam_amount",
    "preparation", "enabled", "icon",
]

_PROCESS_MAP = PROCESS_MAP
_INTENSITY_MAP = INTENSITY_MAP
_AROMA_MAP = AROMA_MAP
_TEMPERATURE_MAP = TEMPERATURE_MAP
_SHOTS_MAP = SHOTS_MAP
_BLEND_MAP = BLEND_MAP

_DIRECTKEY_CATEGORIES = [
    "espresso", "cafe_creme", "cappuccino",
    "latte_macchiato", "milk_froth", "milk", "water",
]

BREW_DIRECTKEY_SCHEMA = vol.Schema({
    vol.Required("entity_id"): cv.entity_id,
    vol.Required("category"): vol.In(_DIRECTKEY_CATEGORIES),
    vol.Optional("two_cups", default=False): cv.boolean,
})

RESET_RECIPE_SCHEMA = vol.Schema({
    vol.Required("entity_id"): cv.entity_id,
    # Base recipes live at 200-223; per-profile DirectKey slots at
    # 302-388 (DIRECTKEY_OFFSET + profile_id * 10 + category). The HD
    # reset command accepts both classes; the machine NACKs unknown ids.
    vol.Optional("recipe_id"): vol.All(
        int,
        vol.Any(vol.Range(min=200, max=223), vol.Range(min=302, max=388)),
    ),
})

def _recipe_portion(value: int) -> int:
    """Reject fractions of a storage unit instead of silently rounding."""
    if isinstance(value, bool) or value % 5:
        raise vol.Invalid("Use whole 5 ml steps")
    return value


# No defaults: a field that is not named keeps its stored value.
SAVE_RECIPE_SCHEMA = vol.Schema({
    vol.Required("entity_id"): cv.entity_id,
    vol.Required("recipe_id"): vol.All(int, vol.Range(min=200, max=223)),
    **{
        vol.Optional(f"{name}{number}"): vol.In(
            [key for key in values if key != "none"] if number == 1 and name == "process" else values
        )
        for number in (1, 2) for name, values in STANDARD_RECIPE_FIELDS.items()
    },
    vol.Optional("portion1_ml"): vol.All(int, vol.Range(min=5, max=250), _recipe_portion),
    vol.Optional("portion2_ml"): vol.All(int, vol.Range(min=0, max=250), _recipe_portion),
})

CONFIRM_PROMPT_SCHEMA = vol.Schema({
    vol.Required("entity_id"): cv.entity_id,
})

NIVONA_WRITE_RECIPE_PARAM_SCHEMA = vol.Schema({
    vol.Required("entity_id"): cv.entity_id,
    vol.Required("selector"): vol.All(int, vol.Range(min=0, max=255)),
    vol.Required("param_key"): vol.In(_NIVONA_PARAM_KEYS),
    vol.Required("value"): vol.All(int, vol.Range(min=-32768, max=2147483647)),
})

NIVONA_WRITE_MYCOFFEE_PARAM_SCHEMA = vol.Schema({
    vol.Required("entity_id"): cv.entity_id,
    vol.Required("slot"): vol.All(int, vol.Range(min=0, max=31)),
    vol.Required("param_key"): vol.In(_NIVONA_PARAM_KEYS),
    vol.Required("value"): vol.All(int, vol.Range(min=-32768, max=2147483647)),
})

SAVE_DIRECTKEY_SCHEMA = vol.Schema({
    vol.Required("entity_id"): cv.entity_id,
    vol.Required("category"): vol.In(_DIRECTKEY_CATEGORIES),
    vol.Optional("profile_id"): vol.All(int, vol.Range(min=0, max=8)),
    vol.Optional("milk_mode1"): vol.In(MILK_MODES),
    vol.Optional("milk_mode2"): vol.In(MILK_MODES),
    vol.Required("process1", default="coffee"): vol.In(_PROCESS_MAP),
    vol.Optional("intensity1", default="medium"): vol.In(_INTENSITY_MAP),
    vol.Optional("aroma1", default="standard"): vol.In(_AROMA_MAP),
    vol.Optional("portion1_ml", default=40): vol.All(int, vol.Range(min=5, max=250)),
    vol.Optional("temperature1", default="normal"): vol.In(_TEMPERATURE_MAP),
    vol.Optional("shots1", default="one"): vol.In(_SHOTS_MAP),
    vol.Optional("process2", default="none"): vol.In(_PROCESS_MAP),
    vol.Optional("intensity2", default="medium"): vol.In(_INTENSITY_MAP),
    vol.Optional("aroma2", default="standard"): vol.In(_AROMA_MAP),
    vol.Optional("portion2_ml", default=0): vol.All(int, vol.Range(min=0, max=250)),
    vol.Optional("temperature2", default="normal"): vol.In(_TEMPERATURE_MAP),
    vol.Optional("shots2", default="none"): vol.In(_SHOTS_MAP),
})

BREW_FREESTYLE_SCHEMA = vol.Schema({
    vol.Optional("source_recipe_id"): cv.positive_int,
    vol.Optional("milk_mode1"): vol.In(MILK_MODES),
    vol.Optional("milk_mode2"): vol.In(MILK_MODES),
    vol.Required("entity_id"): cv.entity_id,
    vol.Required("name", default="Custom"): cv.string,
    vol.Required("process1", default="coffee"): vol.In(_PROCESS_MAP),
    vol.Optional("intensity1", default="medium"): vol.In(_INTENSITY_MAP),
    vol.Optional("aroma1", default="standard"): vol.In(_AROMA_MAP),
    vol.Optional("portion1_ml", default=40): vol.All(int, vol.Range(min=5, max=250)),
    vol.Optional("temperature1", default="normal"): vol.In(_TEMPERATURE_MAP),
    vol.Optional("shots1", default="one"): vol.In(_SHOTS_MAP),
    vol.Optional("blend1", default="hopper_1"): vol.In(_BLEND_MAP),
    vol.Optional("process2", default="none"): vol.In(_PROCESS_MAP),
    vol.Optional("intensity2", default="medium"): vol.In(_INTENSITY_MAP),
    vol.Optional("aroma2", default="standard"): vol.In(_AROMA_MAP),
    vol.Optional("portion2_ml", default=0): vol.All(int, vol.Range(min=0, max=250)),
    vol.Optional("temperature2", default="normal"): vol.In(_TEMPERATURE_MAP),
    vol.Optional("shots2", default="none"): vol.In(_SHOTS_MAP),
    vol.Optional("blend2", default="hopper_1"): vol.In(_BLEND_MAP),
    vol.Optional("two_cups", default=False): cv.boolean,
})


def _async_resolve_clients_for_service(
    hass: HomeAssistant, call: "ServiceCall",
) -> list["MelittaBleClient"]:
    """Resolve target devices in a ServiceCall to MelittaBleClient objects.

    If the call has ``device_id`` targets, resolve them via the device
    registry; otherwise return all configured entries' clients
    (broadcast — useful for a service without explicit targeting).
    """
    from homeassistant.helpers import device_registry as dr  # noqa: PLC0415

    device_ids = set(call.data.get("device_id", []) or [])
    clients: list[MelittaBleClient] = []
    if device_ids:
        dev_reg = dr.async_get(hass)
        for did in device_ids:
            device = dev_reg.async_get(did)
            if device is None:
                continue
            for cfg_entry_id in device.config_entries:
                entry = hass.config_entries.async_get_entry(cfg_entry_id)
                if entry and entry.domain == DOMAIN and hasattr(entry, "runtime_data"):
                    clients.append(entry.runtime_data)
    else:
        for entry in hass.config_entries.async_entries(DOMAIN):
            if hasattr(entry, "runtime_data"):
                clients.append(entry.runtime_data)
    return clients


def _async_register_services(hass: HomeAssistant) -> None:
    """Register integration services (idempotent)."""
    if hass.services.has_service(DOMAIN, SERVICE_BREW_FREESTYLE):
        return
    picture_api.register(hass)

    from .protocol import MachineRecipe, RecipeComponent  # noqa: PLC0415

    def _find_client(entity_id: str) -> MelittaBleClient | None:
        """Find the MelittaBleClient owning a given entity_id.

        Resolves through the entity registry's `config_entry_id`. Earlier
        versions matched by `c.address in ent.unique_id` (substring), which
        is fragile when two machines share a MAC prefix — every entity's
        unique_id contains its address, so a shorter address could be a
        substring of a longer machine's entity unique_id and return the
        wrong client.
        """
        registry = er.async_get(hass)
        ent = registry.async_get(entity_id)
        if ent is None or ent.config_entry_id is None:
            return None
        entry = hass.config_entries.async_get_entry(ent.config_entry_id)
        if entry is None or entry.domain != DOMAIN:
            return None
        if not hasattr(entry, "runtime_data") or not entry.runtime_data:
            return None
        return entry.runtime_data

    async def _handle_brew_freestyle(call: ServiceCall) -> None:
        """Handle brew_freestyle service call."""
        client = _find_client(call.data["entity_id"])
        if client is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="device_not_found",
            )

        comp1 = RecipeComponent(
            process=_PROCESS_MAP[call.data["process1"]],
            shots=component_shots(call.data["process1"], call.data.get("shots1", "one"),
                                  call.data.get("milk_mode1")),
            blend=_BLEND_MAP.get(call.data.get("blend1", "hopper_1"), Blend.BLEND_1),
            intensity=_INTENSITY_MAP[call.data.get("intensity1", "medium")],
            aroma=_AROMA_MAP[call.data.get("aroma1", "standard")],
            temperature=_TEMPERATURE_MAP[call.data.get("temperature1", "normal")],
            portion=call.data.get("portion1_ml", 40) // 5,
        )

        comp2 = RecipeComponent(
            process=_PROCESS_MAP[call.data.get("process2", "none")],
            shots=component_shots(call.data.get("process2", "none"), call.data.get("shots2", "none"),
                                  call.data.get("milk_mode2"), default=0),
            blend=_BLEND_MAP.get(call.data.get("blend2", "hopper_1"), Blend.BLEND_1),
            intensity=_INTENSITY_MAP[call.data.get("intensity2", "medium")],
            aroma=_AROMA_MAP[call.data.get("aroma2", "standard")],
            temperature=_TEMPERATURE_MAP[call.data.get("temperature2", "normal")],
            portion=call.data.get("portion2_ml", 0) // 5,
        )

        if (source_id := call.data.get("source_recipe_id")) is not None:
            source = next((
                recipe for slots in client.directkey_recipes.values()
                for recipe in slots.values() if recipe is not None and recipe.recipe_id == source_id
            ), None)
            if source is None:
                raise ServiceValidationError("The source recipe is no longer available. Reload the recipes.")
            # Keep machine-provided component data when resizing a saved drink.
            # A different process uses the normal Freestyle defaults.
            for component, original in ((comp1, source.component1), (comp2, source.component2)):
                if component.process == original.process:
                    component.reserve = original.reserve
                    if original.blend in (Blend.BARISTA_T, Blend.BLEND_1, Blend.BLEND_2):
                        component.blend = original.blend

        from .const import FREESTYLE_RECIPE_TYPE  # noqa: PLC0415
        two_cups = call.data.get("two_cups", False)
        success = await client.brew_freestyle(
            name=call.data["name"],
            recipe_type=FREESTYLE_RECIPE_TYPE,
            component1=comp1,
            component2=comp2,
            two_cups=two_cups,
        )
        if not success:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="brew_failed",
            )

    hass.services.async_register(
        DOMAIN, SERVICE_BREW_FREESTYLE, _handle_brew_freestyle,
        schema=BREW_FREESTYLE_SCHEMA,
    )

    from .const import DirectKeyCategory  # noqa: PLC0415

    _CATEGORY_MAP = {
        "espresso": DirectKeyCategory.ESPRESSO,
        "cafe_creme": DirectKeyCategory.CAFE_CREME,
        "cappuccino": DirectKeyCategory.CAPPUCCINO,
        "latte_macchiato": DirectKeyCategory.LATTE_MACCHIATO,
        "milk_froth": DirectKeyCategory.MILK_FROTH,
        "milk": DirectKeyCategory.MILK,
        "water": DirectKeyCategory.WATER,
    }

    async def _handle_brew_directkey(call: ServiceCall) -> None:
        """Handle brew_directkey service call."""
        client = _find_client(call.data["entity_id"])
        if client is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="device_not_found",
            )

        category = _CATEGORY_MAP[call.data["category"]]
        two_cups = call.data.get("two_cups", False)
        success = await client.brew_directkey(category, two_cups=two_cups)
        if not success:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="brew_failed",
            )

    async def _handle_save_directkey(call: ServiceCall) -> None:
        """Handle save_directkey service call."""
        client = _find_client(call.data["entity_id"])
        if client is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="device_not_found",
            )

        category = _CATEGORY_MAP[call.data["category"]]
        profile_id = call.data.get("profile_id", client.active_profile)

        comp1 = RecipeComponent(
            process=_PROCESS_MAP[call.data["process1"]],
            shots=component_shots(call.data["process1"], call.data.get("shots1", "one"),
                                  call.data.get("milk_mode1")),
            blend=1,
            intensity=_INTENSITY_MAP[call.data.get("intensity1", "medium")],
            aroma=_AROMA_MAP[call.data.get("aroma1", "standard")],
            temperature=_TEMPERATURE_MAP[call.data.get("temperature1", "normal")],
            portion=call.data.get("portion1_ml", 40) // 5,
        )

        comp2 = RecipeComponent(
            process=_PROCESS_MAP[call.data.get("process2", "none")],
            shots=component_shots(call.data.get("process2", "none"), call.data.get("shots2", "none"),
                                  call.data.get("milk_mode2"), default=0),
            blend=0,
            intensity=_INTENSITY_MAP[call.data.get("intensity2", "medium")],
            aroma=_AROMA_MAP[call.data.get("aroma2", "standard")],
            temperature=_TEMPERATURE_MAP[call.data.get("temperature2", "normal")],
            portion=call.data.get("portion2_ml", 0) // 5,
        )

        success = await client.write_profile_recipe(
            profile_id, category, comp1, comp2,
            preserve_hidden_fields=True,
        )
        if not success:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="save_failed",
            )
        _LOGGER.info(
            "Saved DirectKey recipe: profile=%d, category=%s",
            profile_id, call.data["category"],
        )

    def _recipe_changes(data: Mapping[str, Any], number: int) -> dict[str, int]:
        changes = {
            name: int(values[data[f"{name}{number}"]])
            for name, values in STANDARD_RECIPE_FIELDS.items() if f"{name}{number}" in data
        }
        if f"portion{number}_ml" in data:
            changes["portion"] = data[f"portion{number}_ml"] // 5
        return changes

    def _recipe_fields(recipe: MachineRecipe) -> dict[str, Any]:
        """Describe a recipe with the field names of the action."""
        result: dict[str, Any] = {"recipe_id": recipe.recipe_id}
        for number, component in ((1, recipe.component1), (2, recipe.component2)):
            for name, values in STANDARD_RECIPE_FIELDS.items():
                value = getattr(component, name)
                # An unused second component can hold a hopper without a name.
                word = next((key for key, code in values.items() if code == value), None)
                if word is not None:
                    result[f"{name}{number}"] = word
            result[f"portion{number}_ml"] = component.portion_ml
        return result

    async def _handle_save_recipe(call: ServiceCall) -> dict[str, Any]:
        """Change named fields of a machine recipe and verify the result."""
        client = _find_client(call.data["entity_id"])
        if client is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="device_not_found",
            )
        changes = _recipe_changes(call.data, 1), _recipe_changes(call.data, 2)
        result = await client.update_base_recipe(call.data["recipe_id"], *changes)
        if result is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="save_failed",
            )
        before, expected, after = result
        if after is None:
            raise HomeAssistantError(
                "The recipe write could not be verified. Refresh recipes before trying again.",
            )
        if after != expected:
            raise HomeAssistantError(
                f"The machine did not keep the changes: {_recipe_fields(after)}",
            )
        return {"before": _recipe_fields(before), "after": _recipe_fields(after)}

    hass.services.async_register(
        DOMAIN, SERVICE_SAVE_RECIPE, _handle_save_recipe,
        schema=SAVE_RECIPE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def _handle_reset_recipe(call: ServiceCall) -> None:
        """Handle reset_recipe service call."""
        client = _find_client(call.data["entity_id"])
        if client is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="device_not_found",
            )
        recipe_id = call.data.get("recipe_id")
        if recipe_id is None:
            current = client.selected_recipe
            if current is None:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="no_recipe_selected",
                )
            recipe_id = int(current)
        success = await client.reset_recipe_default(recipe_id)
        if not success:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="reset_failed",
            )
        _LOGGER.info("Reset recipe %d to factory defaults", recipe_id)

    hass.services.async_register(
        DOMAIN, SERVICE_BREW_DIRECTKEY, _handle_brew_directkey,
        schema=BREW_DIRECTKEY_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_SAVE_DIRECTKEY, _handle_save_directkey,
        schema=SAVE_DIRECTKEY_SCHEMA,
    )

    async def _handle_refresh_recipes(call: ServiceCall) -> dict:
        """Refresh device recipes and report freshly read versus expected slots."""
        client = _find_client(call.data["entity_id"])
        if client is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="device_not_found",
            )
        result = await client.refresh_recipes()
        if result is None:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="recipe_refresh_unavailable",
            )
        if not result["base_updated"] and not result["directkey_updated"]:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="recipe_refresh_failed",
            )
        return result

    hass.services.async_register(
        DOMAIN, SERVICE_REFRESH_RECIPES, _handle_refresh_recipes,
        schema=vol.Schema({vol.Required("entity_id"): cv.entity_id}),
        supports_response=SupportsResponse.OPTIONAL,
    )
    async def _handle_confirm_prompt(call: ServiceCall) -> None:
        """Handle confirm_prompt service call."""
        client = _find_client(call.data["entity_id"])
        if client is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="device_not_found",
            )
        success = await client.confirm_prompt()
        if not success:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="confirm_failed",
            )
        _LOGGER.info("Confirmed machine prompt via service call")

    hass.services.async_register(
        DOMAIN, SERVICE_RESET_RECIPE, _handle_reset_recipe,
        schema=RESET_RECIPE_SCHEMA,
    )
    async def _handle_write_recipe_param(call: ServiceCall) -> None:
        client = _find_client(call.data["entity_id"])
        if client is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="device_not_found",
            )
        try:
            success = await client.write_standard_recipe_param(
                call.data["selector"], call.data["param_key"], call.data["value"],
            )
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        if not success:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="write_failed",
            )
        _LOGGER.info(
            "Wrote standard recipe param: selector=%d, %s=%d",
            call.data["selector"], call.data["param_key"], call.data["value"],
        )

    async def _handle_write_mycoffee_param(call: ServiceCall) -> None:
        client = _find_client(call.data["entity_id"])
        if client is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="device_not_found",
            )
        try:
            success = await client.write_mycoffee_param(
                call.data["slot"], call.data["param_key"], call.data["value"],
            )
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        if not success:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="write_failed",
            )
        _LOGGER.info(
            "Wrote MyCoffee param: slot=%d, %s=%d",
            call.data["slot"], call.data["param_key"], call.data["value"],
        )

    hass.services.async_register(
        DOMAIN, SERVICE_CONFIRM_PROMPT, _handle_confirm_prompt,
        schema=CONFIRM_PROMPT_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_WRITE_RECIPE_PARAM, _handle_write_recipe_param,
        schema=NIVONA_WRITE_RECIPE_PARAM_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN, SERVICE_WRITE_MYCOFFEE_PARAM, _handle_write_mycoffee_param,
        schema=NIVONA_WRITE_MYCOFFEE_PARAM_SCHEMA,
    )

    async def _handle_repair_connection(call: ServiceCall) -> None:
        """Manual recovery for a wedged pairing.

        Walks every melitta_barista config entry and triggers the repair
        routine (reload the ESPHome proxy entry that owns the peer).
        Lightweight: at most one ESPHome reload per unique proxy entry,
        even if several Melitta machines share the same proxy.
        """
        reloaded: set[str] = set()
        for entry in hass.config_entries.async_entries(DOMAIN):
            client: MelittaBleClient | None = getattr(entry, "runtime_data", None)
            if client is None:
                continue
            proxy_entry = _find_proxy_entry_for_address(
                hass, client.address, client.ble_source_affinity,
            )
            if proxy_entry and proxy_entry.entry_id in reloaded:
                _LOGGER.info(
                    "repair_connection: proxy %s already scheduled for reload",
                    proxy_entry.entry_id,
                )
                continue
            triggered = await _async_repair_pairing(hass, entry)
            if proxy_entry is not None and triggered:
                reloaded.add(proxy_entry.entry_id)

    hass.services.async_register(
        DOMAIN, SERVICE_REPAIR_CONNECTION, _handle_repair_connection,
    )

    async def _handle_sync_clock(call: ServiceCall) -> None:
        """Push HA local time to the machine RTC (setting 21)."""
        clients = _async_resolve_clients_for_service(hass, call)
        if not clients:
            raise HomeAssistantError("No Melitta machine configured")
        now = dt_util.now()
        minutes = now.hour * 60 + now.minute
        any_fail = False
        for client in clients:
            if not client.connected:
                raise HomeAssistantError(
                    f"Machine {client.address} not connected",
                )
            ok = await client.write_setting(21, minutes)
            if not ok:
                any_fail = True
        if any_fail:
            raise HomeAssistantError("Clock sync write rejected by machine")

    if not hass.services.has_service(DOMAIN, SERVICE_SYNC_CLOCK):
        hass.services.async_register(
            DOMAIN, SERVICE_SYNC_CLOCK, _handle_sync_clock,
        )


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    from ._stat_history import STAT_HISTORY_KEY

    debug_ws.clear_entry(hass, entry.entry_id, unload=True)
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok:
        clock_coord = hass.data.get(DOMAIN, {}).pop(
            _async_clock_coordinator_key(entry.entry_id), None,
        )
        if clock_coord is not None:
            clock_coord.stop()
        client: MelittaBleClient = entry.runtime_data
        await client.disconnect()
        history = hass.data.get(STAT_HISTORY_KEY, {}).pop(entry.entry_id, None)
        if history is not None:
            await history.flush()

    # On the last config entry: tear down domain-wide stuff (panel, Sommelier DB,
    # and the services registered globally for the domain). Gated on unload_ok so
    # we don't rip out shared resources while platform entities are still live.
    if unload_ok:
        remaining = [
            e for e in hass.config_entries.async_entries(DOMAIN)
            if e.entry_id != entry.entry_id
        ]
        if not remaining:
            _async_unregister_panel(hass)
            domain_data = hass.data.get(DOMAIN, {})
            db = domain_data.pop("sommelier_db", None)
            if db is not None:
                await db.async_close()
                _LOGGER.debug("Sommelier DB closed")

            for service in (
                SERVICE_BREW_FREESTYLE,
                SERVICE_BREW_DIRECTKEY,
                SERVICE_SAVE_DIRECTKEY,
                SERVICE_REFRESH_RECIPES,
                SERVICE_RESET_RECIPE,
                SERVICE_SAVE_RECIPE,
                SERVICE_CONFIRM_PROMPT,
                SERVICE_WRITE_RECIPE_PARAM,
                SERVICE_WRITE_MYCOFFEE_PARAM,
                SERVICE_REPAIR_CONNECTION,
                SERVICE_SYNC_CLOCK,
                picture_api.UPLOAD,
            ):
                if hass.services.has_service(DOMAIN, service):
                    hass.services.async_remove(DOMAIN, service)

    return unload_ok


def _runtime_configuration(entry: ConfigEntry) -> dict[str, Any]:
    """Return effective entry settings that require recreating the BLE client."""
    config = entry.as_dict()
    config.pop("modified_at", None)
    # HA materializes every default shown on the advanced form on submission.
    # Switching only the debugger should leave the existing connection running.
    config["options"] = {
        CONF_BLE_CONNECT_TIMEOUT: DEFAULT_BLE_CONNECT_TIMEOUT,
        CONF_PAIR_TIMEOUT: DEFAULT_PAIR_TIMEOUT,
        CONF_RECIPE_RETRIES: DEFAULT_RECIPE_RETRIES,
        CONF_INITIAL_CONNECT_DELAY: DEFAULT_INITIAL_CONNECT_DELAY,
        CONF_AUTO_SYNC_CLOCK: DEFAULT_AUTO_SYNC_CLOCK,
        CONF_AUTO_SYNC_DRIFT_MINUTES: DEFAULT_AUTO_SYNC_DRIFT_MINUTES,
        CONF_AUTO_SYNC_DAILY_TIME: DEFAULT_AUTO_SYNC_DAILY_TIME,
        **entry.options,
    }
    config["options"].pop(CONF_BLE_DEBUGGER, None)
    return config


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove saved readings, profile and favorites of a deleted entry."""
    from ._stat_history import statistics_store

    await statistics_store(hass, entry.entry_id).async_remove()
    await profile_store(hass, entry.entry_id).async_remove()
    await async_remove_favorites_store(hass, entry.entry_id)


async def _async_update_listener(
    hass: HomeAssistant, entry: ConfigEntry, *, configured: dict[str, Any]
) -> None:
    """Revoke debugger sessions and reload when the runtime configuration changes."""
    if (
        configured["options"].get(CONF_AUTO_CONFIRM_EASY_CLEAN) is True
        and entry.options.get(CONF_AUTO_CONFIRM_EASY_CLEAN) is not True
    ):
        entry.runtime_data.set_auto_confirm_easy_clean(False)
    debug_ws.clear_entry(hass, entry.entry_id)
    if _runtime_configuration(entry) != configured:
        await hass.config_entries.async_reload(entry.entry_id)
