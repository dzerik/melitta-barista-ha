"""Config flow for the multi-brand coffee-machine integration (Melitta / Nivona)."""

import logging
from typing import Any

import voluptuous as vol
from bleak import BleakScanner
from bleak.exc import BleakError
from homeassistant.components import bluetooth as ha_bluetooth
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import ConfigFlow, OptionsFlow, ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_NAME
from homeassistant.core import callback
from homeassistant.config_entries import ConfigFlowResult
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .ble_client import MELITTA_SERVICE_UUID
from .scanner_reach import (
    advertisement_only_scanner_names,
    async_scanner_sightings,
)
from .const import (
    BLE_PREFIXES_ALL,
    DOMAIN,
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
    CONF_AUTO_SYNC_CLOCK,
    CONF_AUTO_SYNC_DRIFT_MINUTES,
    CONF_AUTO_SYNC_DAILY_TIME,
    DEFAULT_POLL_INTERVAL,
    DEFAULT_RECONNECT_DELAY,
    DEFAULT_RECONNECT_MAX_DELAY,
    DEFAULT_MAX_CONSECUTIVE_ERRORS,
    DEFAULT_FRAME_TIMEOUT,
    DEFAULT_BLE_CONNECT_TIMEOUT,
    DEFAULT_PAIR_TIMEOUT,
    DEFAULT_RECIPE_RETRIES,
    DEFAULT_INITIAL_CONNECT_DELAY,
    DEFAULT_AUTO_CONFIRM_PROMPTS,
    DEFAULT_AUTO_SYNC_CLOCK,
    DEFAULT_AUTO_SYNC_DRIFT_MINUTES,
    DEFAULT_AUTO_SYNC_DAILY_TIME,
    DEFAULT_BRAND,
)

_LOGGER = logging.getLogger("melitta_barista")

PAIR_TIMEOUT = DEFAULT_PAIR_TIMEOUT


def _validate_hhmm(value: object) -> str:
    """Voluptuous validator for HH:MM strings.

    Accepts any HH:MM where 00 <= HH <= 23 and 00 <= MM <= 59.
    Canonicalises single-digit inputs: ``"9:5"`` → ``"09:05"``.
    Raises ``vol.Invalid`` for anything outside that range or wrong shape.
    """
    if not isinstance(value, str):
        raise vol.Invalid("must be a string")
    parts = value.split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        raise vol.Invalid("must be HH:MM")
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise vol.Invalid("must be in 00:00..23:59")
    return f"{h:02d}:{m:02d}"

# Neutral fallback shown when brand cannot be inferred from the BLE
# advertisement (e.g. manual MAC entry before connection).
_FALLBACK_NAME = "Smart Coffee Machine"


def _suggested_name(local_name: str | None) -> str:
    """Derive a user-facing default name from the BLE advertisement.

    If the local_name matches a registered brand profile, use the brand
    name prefix (``"Melitta Smart Coffee Machine"`` /
    ``"Nivona Smart Coffee Machine"``); otherwise fall back to a neutral
    label so we never mis-brand a device we have not identified.
    """
    from .brands import detect_from_advertisement  # noqa: PLC0415
    profile = detect_from_advertisement(local_name) if local_name else None
    if profile is None:
        return _FALLBACK_NAME
    return f"{profile.brand_name} {_FALLBACK_NAME}"


def _describe_advertisement(
    local_name: str | None,
) -> dict[str, str]:
    """Extract everything we can know about a device before connecting.

    Returns a dict with ``brand`` / ``model`` / ``family`` / ``display``
    keys — all strings (possibly empty). ``model`` is always brand-stripped
    (capability ``model_name`` may carry the brand prefix, e.g.
    ``"Nivona NICR 79x"``) and ``display`` is the canonical
    ``"Brand Model"`` label used for entry titles, the discovery picker and
    form placeholders — composing them naively used to yield
    ``"Nivona Nivona NICR 79x"`` (issue #10).
    """
    from .brands import detect_from_advertisement  # noqa: PLC0415

    if not local_name:
        return {"brand": "", "model": "", "family": "", "display": "Unknown"}

    profile = detect_from_advertisement(local_name)
    if profile is None:
        return {
            "brand": "",
            "model": "",
            "family": "",
            "display": local_name,
        }

    family = profile.detect_family(local_name) or ""
    try:
        caps = profile.capabilities_for(family) if family else None
    except KeyError:
        caps = None

    model = caps.model_name if caps is not None else ""
    if model and model.lower().startswith(profile.brand_name.lower() + " "):
        model = model[len(profile.brand_name) + 1:]
    display = (
        f"{profile.brand_name} {model}".strip() if model
        else profile.brand_name
    )
    return {
        "brand": profile.brand_name,
        "model": model,
        "family": family,
        "display": display,
    }


class MelittaBaristaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the config flow for Melitta and Nivona coffee machines."""

    VERSION = 3
    MINOR_VERSION = 2

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Get the options flow handler."""
        return MelittaOptionsFlow(config_entry)

    def __init__(self) -> None:
        self._discovered_devices: dict[str, str] = {}
        self._address: str | None = None
        self._name: str | None = None
        # Brand chosen by the user in async_step_brand when the
        # advertisement carried no recognizable name (issue #10 —
        # a Nivona used to be silently created as brand=melitta).
        self._brand_slug: str | None = None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle user-initiated setup."""
        errors: dict[str, str] = {}

        if user_input is not None:
            if user_input.get(CONF_ADDRESS) == "manual":
                return await self.async_step_manual()

            address = user_input[CONF_ADDRESS]
            # _discovered_devices values are the raw advertisement
            # local_names — if the entry is missing, fall back to a
            # brand-neutral label.
            name = self._discovered_devices.get(address, _FALLBACK_NAME)

            await self.async_set_unique_id(address.replace(":", "").lower())
            self._abort_if_unique_id_configured()

            self._address = address
            self._name = name
            return await self.async_step_brand()

        # Scan for devices
        await self._async_discover_devices()

        if not self._discovered_devices:
            return await self.async_step_manual()

        # Picker labels: "Nivona NICR 8107 · 8107000001----- · MAC".
        # Falls back to "name (MAC)" when the advertisement can't be
        # resolved to a known brand/model.
        options: dict[str, str] = {}
        for addr, name in self._discovered_devices.items():
            desc = _describe_advertisement(name)
            if desc["display"] and desc["display"] != name:
                options[addr] = f"{desc['display']} · {name} · {addr}"
            else:
                options[addr] = f"{name} ({addr})"
        options["manual"] = "Enter address manually..."

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_ADDRESS): vol.In(options),
            }),
            errors=errors,
        )

    async def _async_discover_devices(self) -> None:
        """Discover supported coffee machines via HA bluetooth and BLE scan."""
        self._discovered_devices = {}

        # Try HA bluetooth integration first. ``connectable=False`` also
        # lists machines seen only through advertisement-only scanners
        # (Shelly, SMLIGHT): picking one then reaches the pair step, which
        # explains why it cannot be controlled instead of the machine
        # silently never appearing (issue #44).
        try:
            for info in async_discovered_service_info(
                self.hass, connectable=False,
            ):
                for uuid in info.service_uuids:
                    if MELITTA_SERVICE_UUID in uuid.lower():
                        # If the peripheral didn't advertise a local_name,
                        # label it with the detected brand when possible,
                        # else a neutral placeholder with the MAC.
                        fallback = f"{_suggested_name(None)} ({info.address})"
                        self._discovered_devices[info.address] = (
                            info.name or fallback
                        )
        except (AttributeError, ValueError):
            _LOGGER.debug("HA bluetooth not available, falling back to direct scan")

        # Fallback: direct BLE scan. This bypasses HA's bluetooth integration
        # and therefore the ESPHome BLE proxy too — in a proxy-only setup it
        # will fail with OSError/BleakError because there is no local
        # adapter. We log loudly so the empty-discovery case is debuggable
        # but keep the call as a last resort for hosts where HA's bluetooth
        # integration hasn't picked up the adapter yet.
        if not self._discovered_devices:
            _LOGGER.warning(
                "HA bluetooth returned no matching devices; falling back to a "
                "direct BleakScanner. This bypasses HA's bluetooth integration "
                "(including ESPHome BLE proxies) and may fail without a local "
                "Bluetooth adapter."
            )
            from .brands import detect_from_advertisement  # noqa: PLC0415
            try:
                devices = await BleakScanner.discover(timeout=10.0)
                for device in devices:
                    if not device.name:
                        continue
                    # Match either brand's advertisement regex, or the
                    # legacy Melitta prefix set / "melitta"/"barista"
                    # substrings (pre-regex discovery).
                    if (
                        detect_from_advertisement(device.name) is not None
                        or any(device.name.startswith(p) for p in BLE_PREFIXES_ALL)
                        or "melitta" in device.name.lower()
                        or "barista" in device.name.lower()
                        or "nivona" in device.name.lower()
                    ):
                        self._discovered_devices[device.address] = device.name
            except (OSError, BleakError):
                _LOGGER.exception(
                    "Fallback BLE scan failed (likely no local adapter); "
                    "use Manual entry to add the machine by MAC"
                )

    async def async_step_manual(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle manual address entry."""
        errors: dict[str, str] = {}

        if user_input is not None:
            address = user_input[CONF_ADDRESS].strip().upper()
            name = user_input.get(CONF_NAME, _FALLBACK_NAME)

            # Basic MAC address validation
            if len(address.replace(":", "").replace("-", "")) != 12:
                errors[CONF_ADDRESS] = "invalid_address"
            else:
                # Normalize address format
                clean = address.replace(":", "").replace("-", "")
                address = ":".join(clean[i:i+2] for i in range(0, 12, 2))

                await self.async_set_unique_id(clean.lower())
                self._abort_if_unique_id_configured()

                self._address = address
                self._name = name
                return await self.async_step_brand()

        return self.async_show_form(
            step_id="manual",
            data_schema=vol.Schema({
                vol.Required(CONF_ADDRESS): str,
                vol.Optional(CONF_NAME, default=_FALLBACK_NAME): str,
            }),
            errors=errors,
        )

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle bluetooth discovery."""
        address = discovery_info.address
        name = discovery_info.name or _suggested_name(None)

        await self.async_set_unique_id(address.replace(":", "").lower())
        self._abort_if_unique_id_configured()

        self._address = address
        self._name = name

        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm bluetooth discovery."""
        if user_input is not None:
            return await self.async_step_brand()

        desc = _describe_advertisement(self._name)
        return self.async_show_form(
            step_id="bluetooth_confirm",
            description_placeholders={
                "name": self._name or _FALLBACK_NAME,
                "brand": desc["brand"] or _FALLBACK_NAME,
                "model": desc["model"] or "—",
                "address": self._address or "",
            },
        )

    async def async_step_brand(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the brand when it cannot be inferred from the advertisement.

        Melitta and Nivona machines share the same BLE module and service
        UUID; only the advertised name tells them apart. When the
        advertisement carries no recognizable name, guessing is fatal — a
        Nivona driven with the Melitta protocol can never connect (issue
        #10). Auto-skips (no extra step shown) whenever detection succeeds,
        so known-brand devices see no UX change.
        """
        from .brands import all_profiles, detect_from_advertisement  # noqa: PLC0415

        if user_input is not None:
            self._brand_slug = user_input[CONF_BRAND]
            return await self.async_step_pair()

        profile = detect_from_advertisement(self._name)
        if profile is not None:
            self._brand_slug = profile.brand_slug
            return await self.async_step_pair()

        options = {
            slug: prof.brand_name for slug, prof in all_profiles().items()
        }
        return self.async_show_form(
            step_id="brand",
            data_schema=vol.Schema({
                vol.Required(CONF_BRAND, default=DEFAULT_BRAND): vol.In(options),
            }),
            description_placeholders={
                "name": self._name or _FALLBACK_NAME,
                "address": self._address or "",
            },
        )

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pair with the coffee machine via BLE.

        Before any pairing attempt, a machine that is visible only through
        advertisement-only scanners is reported as such — on first render
        and again on submit — because pairing through those can never
        succeed and the generic pairing errors would point the user at the
        machine instead of at the Bluetooth setup.
        """
        errors: dict[str, str] = {}
        unreachable_via = (
            advertisement_only_scanner_names(
                async_scanner_sightings(self.hass, self._address)
            )
            if self._address else []
        )

        if unreachable_via:
            _LOGGER.warning(
                "%s is visible only through Bluetooth scanners that cannot "
                "open connections (%s); an ESPHome Bluetooth proxy or a local "
                "adapter within range is required",
                self._address, ", ".join(unreachable_via),
            )
            errors["base"] = "no_connectable_scanner"
        elif user_input is not None:
            # User pressed submit — attempt pairing
            pair_result = await self._async_try_pair()

            if pair_result == "ok":
                from .brands import (  # noqa: PLC0415
                    detect_from_advertisement,
                    get_profile,
                )

                profile = detect_from_advertisement(self._name)
                brand_slug = self._brand_slug or (
                    profile.brand_slug if profile else DEFAULT_BRAND
                )
                # Prefer a human title like "Nivona NICR 8107" over the
                # raw advertisement local_name "8107000001-----". When
                # detection failed but the user picked a brand in
                # async_step_brand, brand the neutral label accordingly;
                # a custom user-typed name (manual path) wins over both.
                desc = _describe_advertisement(self._name)
                friendly = desc["display"] or _suggested_name(self._name)
                if not desc["brand"]:
                    if self._name and self._name != _FALLBACK_NAME and (
                        not self._name.startswith("Unknown")
                    ):
                        friendly = self._name
                    else:
                        try:
                            brand_name = get_profile(brand_slug).brand_name
                        except KeyError:
                            brand_name = ""
                        friendly = (
                            f"{brand_name} {_FALLBACK_NAME}".strip()
                            if brand_name else _suggested_name(self._name)
                        )
                # Defense-in-depth (issue #10 duplicate entries): the
                # uniqueness check at step entry can be arbitrarily stale —
                # a second flow (discovery card + manual add) passes it
                # while no entry exists yet, and both then create one.
                # Re-verify at creation time, when it actually matters.
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=friendly,
                    data={
                        CONF_ADDRESS: self._address,
                        CONF_NAME: friendly,
                        CONF_BRAND: brand_slug,
                    },
                )
            else:
                errors["base"] = pair_result

        desc = _describe_advertisement(self._name)
        brand_label = desc["brand"]
        if not brand_label and self._brand_slug:
            from .brands import get_profile  # noqa: PLC0415
            try:
                brand_label = get_profile(self._brand_slug).brand_name
            except KeyError:
                brand_label = ""
        return self.async_show_form(
            step_id="pair",
            description_placeholders={
                "name": self._name or _FALLBACK_NAME,
                "brand": brand_label or _FALLBACK_NAME,
                "model": desc["model"] or "—",
                "address": self._address or "",
                "scanners": ", ".join(unreachable_via),
            },
            errors=errors,
        )

    def _device_via_remote_scanner(self) -> bool:
        """True when the device is currently reachable via a remote scanner.

        With an ESPHome BLE proxy the device may be visible only through
        the proxy while a (possibly unused) local BlueZ adapter also
        exists on the host. D-Bus pairing against the local adapter then
        introspects a device object hci0 has never seen and fails with
        InterfaceNotFoundError (community forum post #4, Spitfyre) —
        bonding must be left to the proxy instead.
        """
        try:
            from homeassistant.components import bluetooth  # noqa: PLC0415

            info = bluetooth.async_last_service_info(
                self.hass, self._address, connectable=True
            )
            if info is None:
                return False
            scanner = bluetooth.async_scanner_by_source(self.hass, info.source)
            return isinstance(scanner, bluetooth.BaseHaRemoteScanner)
        except Exception:  # noqa: BLE001 — registry probing must never break the flow
            _LOGGER.debug("Remote-scanner detection failed", exc_info=True)
            return False

    async def _async_try_pair(self) -> str:
        """Attempt pre-pairing with the device.

        Tries D-Bus BlueZ Agent1 pairing first (works with local BT adapter).
        If D-Bus is unavailable (ESPHome proxy, non-Linux, container) or the
        device is only reachable through a remote (ESPHome proxy) scanner,
        returns "ok" — pairing will be handled automatically by Bleak's
        pair=True parameter during the actual BLE connection.
        """
        if not self._address:
            return "cannot_connect"

        if self._device_via_remote_scanner():
            _LOGGER.info(
                "Device %s is reachable via a remote (ESPHome BLE proxy) "
                "scanner — skipping D-Bus pairing; bonding is handled by "
                "the proxy on connect",
                self._address,
            )
            return "ok"

        try:
            from .ble_agent import async_pair_device
        except ImportError:
            _LOGGER.info(
                "dbus-fast not available — pairing will be handled "
                "automatically by Bleak on connect (pair=True)"
            )
            return "ok"

        return await async_pair_device(self._address, timeout=PAIR_TIMEOUT)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle reconfiguration (change BLE address or device name)."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()

        if user_input is not None:
            address = user_input[CONF_ADDRESS].strip().upper()
            name = user_input.get(CONF_NAME, entry.data.get(CONF_NAME, ""))

            if len(address.replace(":", "").replace("-", "")) != 12:
                errors[CONF_ADDRESS] = "invalid_address"
            else:
                clean = address.replace(":", "").replace("-", "")
                address = ":".join(clean[i:i+2] for i in range(0, 12, 2))

                await self.async_set_unique_id(clean.lower())
                self._abort_if_unique_id_mismatch()

                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={CONF_ADDRESS: address, CONF_NAME: name},
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema({
                vol.Required(
                    CONF_ADDRESS,
                    default=entry.data.get(CONF_ADDRESS, ""),
                ): str,
                vol.Optional(
                    CONF_NAME,
                    default=entry.data.get(CONF_NAME, _FALLBACK_NAME),
                ): str,
            }),
            errors=errors,
        )


class MelittaOptionsFlow(OptionsFlow):
    """Handle the options flow for the coffee-machine integration."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        self._config_entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show options menu."""
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "basic", "bluetooth_source", "advanced", "repair", "full_pair",
            ],
        )

    async def async_step_bluetooth_source(
        self, user_input: dict[str, Any] | None = None,
    ) -> ConfigFlowResult:
        """Configure bond-aware Bluetooth adapter affinity.

        Automatic mode remembers the scanner source that last completed an
        encrypted handshake. Selecting a different explicit source is a
        deliberate bond migration: the user should put the coffee machine in
        pairing mode so that source can create a fresh bond.
        """
        if user_input is not None:
            new_options = {**self._config_entry.options, **user_input}
            return self.async_create_entry(title="", data=new_options)

        address = self._config_entry.data.get(CONF_ADDRESS, "")
        choices: list[SelectOptionDict] = [
            # ``auto`` is translated client-side through the selector key.
            # Scanner names/MACs are dynamic and remain literal labels.
            SelectOptionDict(value=BLUETOOTH_SOURCE_AUTO, label="auto"),
        ]
        choice_values = {BLUETOOTH_SOURCE_AUTO}
        try:
            scanner_devices = ha_bluetooth.async_scanner_devices_by_address(
                self.hass, address, connectable=True,
            )
        except Exception:  # noqa: BLE001 — options must remain usable mid-reload
            scanner_devices = []

        for scanner_device in scanner_devices:
            scanner = scanner_device.scanner
            source = getattr(scanner, "source", None)
            if not source:
                continue
            name = getattr(scanner, "name", None) or getattr(scanner, "adapter", None)
            source_value = str(source)
            choices.append(
                SelectOptionDict(
                    value=source_value,
                    label=(
                        f"{name} ({source_value})"
                        if name and str(name) != source_value
                        else source_value
                    ),
                )
            )
            choice_values.add(source_value)

        current = self._config_entry.options.get(
            CONF_BLUETOOTH_SOURCE, DEFAULT_BLUETOOTH_SOURCE,
        )
        if current != BLUETOOTH_SOURCE_AUTO and current not in choice_values:
            # Keep a saved but currently missing source selectable without
            # embedding an English status suffix in the backend schema. The
            # localized Repair issue explains source unavailability.
            choices.append(SelectOptionDict(value=current, label=current))

        client = getattr(self._config_entry, "runtime_data", None)
        bonded_source = getattr(client, "last_connected_source", None) or getattr(
            client, "ble_source_affinity", None,
        )

        return self.async_show_form(
            step_id="bluetooth_source",
            data_schema=vol.Schema({
                vol.Required(
                    CONF_BLUETOOTH_SOURCE, default=current,
                ): SelectSelector(
                    SelectSelectorConfig(
                        options=choices,
                        translation_key="bluetooth_source",
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
            }),
            description_placeholders={
                # Em dash is intentionally language-neutral; the surrounding
                # localized sentence explains that no bonded source is known.
                "bonded_source": bonded_source or "—",
            },
        )

    async def async_step_full_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Hard pairing recovery — wipe ESP bond table AND reload proxy.

        Use this when soft "Repair connection" doesn't recover the
        wedge — the proxy is holding a stale LTK that the machine
        refuses, and only a fresh SMP exchange will accept it.

        Requires the `clear_ble_bonds` action wired in the user's
        ESPHome YAML (see esphome/ble-proxy-xiao-c6.yaml in the repo).
        Without it we still do the soft path and show an instructive
        message telling the user to add the action.
        """
        if user_input is not None:
            from . import _async_force_repair  # noqa: PLC0415

            try:
                result = await _async_force_repair(self.hass, self._config_entry)
            except Exception:
                _LOGGER.exception("Manual full_pair failed")
                return self.async_abort(reason="full_pair_failed")

            if not result["proxy_reloaded"]:
                # No proxy found — local-adapter fallback.
                return self.async_abort(reason="full_pair_local_only")
            if result["service_missing"]:
                return self.async_abort(
                    reason="full_pair_no_action",
                    description_placeholders={
                        "service": result["service_name"] or "unknown",
                    },
                )
            if result["bond_cleared"]:
                return self.async_abort(reason="full_pair_done")
            return self.async_abort(reason="full_pair_partial")

        return self.async_show_form(
            step_id="full_pair",
            data_schema=vol.Schema({}),
        )

    async def async_step_repair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Manual pairing recovery — same routine as the auto-trigger.

        See `_async_repair_pairing` in __init__.py for the full mechanism.
        TL;DR: reloads the ESPHome BLE proxy config entry that owns the
        scanner for this machine, which evicts the cached BLEDevice from
        habluetooth's `_previous_service_info`. Next advertisement
        rebuilds it with fresh `details["source"]` / `details["address_type"]`
        and the next `pair=True` succeeds.
        """
        if user_input is not None:
            # Run the same routine the reconnect loop calls automatically.
            # Importing lazily to avoid a circular import at module-load.
            from . import _async_repair_pairing  # noqa: PLC0415

            try:
                proxy_reloaded = await _async_repair_pairing(
                    self.hass, self._config_entry,
                )
            except Exception:
                _LOGGER.exception("Manual repair_connection failed")
                return self.async_abort(reason="repair_failed")
            return self.async_abort(
                reason=(
                    "repair_proxy_reloaded" if proxy_reloaded
                    else "repair_local_reconnect"
                ),
            )

        # First time through: show a confirmation form so the user
        # explicitly opts in (the routine briefly disconnects + reloads
        # the ESPHome entry which can affect other peers on the same
        # proxy).
        return self.async_show_form(
            step_id="repair",
            data_schema=vol.Schema({}),
        )

    async def async_step_basic(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle basic options."""
        if user_input is not None:
            new_options = {**self._config_entry.options, **user_input}
            return self.async_create_entry(title="", data=new_options)

        options = self._config_entry.options
        melitta_options = {}
        if self._config_entry.data.get(CONF_BRAND, DEFAULT_BRAND) == "melitta":
            melitta_options[vol.Optional(
                CONF_AUTO_CONFIRM_EASY_CLEAN,
                default=options.get(CONF_AUTO_CONFIRM_EASY_CLEAN, False),
            )] = bool
        return self.async_show_form(
            step_id="basic",
            data_schema=vol.Schema({
                vol.Optional(
                    CONF_POLL_INTERVAL,
                    default=options.get(CONF_POLL_INTERVAL, DEFAULT_POLL_INTERVAL),
                ): vol.All(vol.Coerce(float), vol.Range(min=1.0, max=60.0)),
                vol.Optional(
                    CONF_RECONNECT_DELAY,
                    default=options.get(CONF_RECONNECT_DELAY, DEFAULT_RECONNECT_DELAY),
                ): vol.All(vol.Coerce(float), vol.Range(min=1.0, max=60.0)),
                vol.Optional(
                    CONF_RECONNECT_MAX_DELAY,
                    default=options.get(CONF_RECONNECT_MAX_DELAY, DEFAULT_RECONNECT_MAX_DELAY),
                ): vol.All(vol.Coerce(float), vol.Range(min=30.0, max=3600.0)),
                vol.Optional(
                    CONF_MAX_CONSECUTIVE_ERRORS,
                    default=options.get(CONF_MAX_CONSECUTIVE_ERRORS, DEFAULT_MAX_CONSECUTIVE_ERRORS),
                ): vol.All(int, vol.Range(min=1, max=20)),
                vol.Optional(
                    CONF_FRAME_TIMEOUT,
                    default=options.get(CONF_FRAME_TIMEOUT, DEFAULT_FRAME_TIMEOUT),
                ): vol.All(int, vol.Range(min=2, max=30)),
                vol.Optional(
                    CONF_AUTO_CONFIRM_PROMPTS,
                    default=options.get(
                        CONF_AUTO_CONFIRM_PROMPTS, DEFAULT_AUTO_CONFIRM_PROMPTS,
                    ),
                ): bool,
                **melitta_options,
                vol.Optional(
                    CONF_FAMILY_OVERRIDE,
                    default=options.get(CONF_FAMILY_OVERRIDE, ""),
                ): self._family_override_selector(),
            }),
        )

    def _family_override_selector(self):
        """Build a brand-aware family-key dropdown (empty = auto-detect)."""
        from .brands import get_profile  # noqa: PLC0415
        brand_slug = self._config_entry.data.get(CONF_BRAND, "melitta")
        try:
            profile = get_profile(brand_slug)
            families = sorted(profile.families.keys())
        except Exception:
            families = []
        return vol.In([""] + families)

    async def async_step_advanced(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle advanced options.

        Keep custom validation out of the voluptuous schema returned to the
        frontend. Home Assistant serializes that schema before rendering the
        form, and arbitrary callables such as ``_validate_hhmm`` are not
        frontend-serializable. Validate/normalise the HH:MM field explicitly
        on submit instead.
        """
        options = self._config_entry.options
        errors: dict[str, str] = {}
        form_values = dict(options)

        if user_input is not None:
            normalized_input = dict(user_input)
            form_values.update(user_input)

            if CONF_AUTO_SYNC_DAILY_TIME in normalized_input:
                try:
                    normalized_input[CONF_AUTO_SYNC_DAILY_TIME] = _validate_hhmm(
                        normalized_input[CONF_AUTO_SYNC_DAILY_TIME]
                    )
                except vol.Invalid:
                    errors[CONF_AUTO_SYNC_DAILY_TIME] = "invalid_time"

            if not errors:
                new_options = {**options, **normalized_input}
                return self.async_create_entry(title="", data=new_options)

        return self.async_show_form(
            step_id="advanced",
            data_schema=vol.Schema({
                vol.Optional(
                    CONF_BLE_DEBUGGER, default=form_values.get(CONF_BLE_DEBUGGER, False),
                ): bool,
                vol.Optional(
                    CONF_BLE_CONNECT_TIMEOUT,
                    default=form_values.get(
                        CONF_BLE_CONNECT_TIMEOUT, DEFAULT_BLE_CONNECT_TIMEOUT,
                    ),
                ): vol.All(vol.Coerce(float), vol.Range(min=5.0, max=60.0)),
                vol.Optional(
                    CONF_PAIR_TIMEOUT,
                    default=form_values.get(CONF_PAIR_TIMEOUT, DEFAULT_PAIR_TIMEOUT),
                ): vol.All(vol.Coerce(float), vol.Range(min=10.0, max=120.0)),
                vol.Optional(
                    CONF_RECIPE_RETRIES,
                    default=form_values.get(CONF_RECIPE_RETRIES, DEFAULT_RECIPE_RETRIES),
                ): vol.All(int, vol.Range(min=1, max=10)),
                vol.Optional(
                    CONF_INITIAL_CONNECT_DELAY,
                    default=form_values.get(
                        CONF_INITIAL_CONNECT_DELAY, DEFAULT_INITIAL_CONNECT_DELAY,
                    ),
                ): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=30.0)),
                vol.Optional(
                    CONF_AUTO_SYNC_CLOCK,
                    default=form_values.get(CONF_AUTO_SYNC_CLOCK, DEFAULT_AUTO_SYNC_CLOCK),
                ): bool,
                vol.Optional(
                    CONF_AUTO_SYNC_DRIFT_MINUTES,
                    default=form_values.get(
                        CONF_AUTO_SYNC_DRIFT_MINUTES, DEFAULT_AUTO_SYNC_DRIFT_MINUTES,
                    ),
                ): vol.All(vol.Coerce(int), vol.Range(min=0, max=60)),
                vol.Optional(
                    CONF_AUTO_SYNC_DAILY_TIME,
                    default=form_values.get(
                        CONF_AUTO_SYNC_DAILY_TIME, DEFAULT_AUTO_SYNC_DAILY_TIME,
                    ),
                ): str,
            }),
            errors=errors,
        )
