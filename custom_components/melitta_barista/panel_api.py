"""WebSocket API serving the admin SPA panel.

Sommelier-specific endpoints live in `sommelier_api.py`; the ones registered
here are panel-wide (status, diagnostics, recipes, producers, additives).
Callers always pass `entry_id` so that multi-machine setups address a
specific config entry. The handlers below stay synchronous when they only
read in-memory client state, and use `async_response` when DB I/O is involved.
"""

from __future__ import annotations

import asyncio
import json
import logging
import pathlib
import re
import struct
import time
from collections import deque
from collections.abc import Mapping
from typing import Any, Literal

import voluptuous as vol
from pydantic import BaseModel, Field, ValidationError

from homeassistant.components import websocket_api
from homeassistant.components.websocket_api import async_register_command
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv

from . import debug_ws
from .status_editor import display_status, ws_status_profile
from .ai_recipes import LLM_TIMEOUT
from .const import (
    API_VERSION,
    AROMA_MAP,
    DirectKeyCategory,
    DOMAIN,
    INTENSITY_MAP,
    MACHINE_MODEL_NAMES,
    PROCESS_MAP,
    PROMPT_MANIPULATIONS,
    RECIPE_NAMES,
    SHOTS_MAP,
    TEMPERATURE_MAP,
    get_directkey_id,
)
from .scanner_reach import async_scanner_sightings, bluetooth_observations
from .ui_contract import (
    ContractNotReadyError,
    build_icon_spec,
    build_ui_contract,
    component_to_tokens,
    configured_recipe_identity,
)

_LOGGER = logging.getLogger("melitta_barista")

# Reverse-lookup tables (int → string) for serialising recipe components.
_SHOTS_NAMES = {v: k for k, v in SHOTS_MAP.items()}
_INTENSITY_NAMES = {v: k for k, v in INTENSITY_MAP.items()}
_AROMA_NAMES = {v: k for k, v in AROMA_MAP.items()}
_TEMPERATURE_NAMES = {v: k for k, v in TEMPERATURE_MAP.items()}


# ── helpers ──────────────────────────────────────────────────────────────


def _resolve_entry(hass: HomeAssistant, entry_id: str) -> ConfigEntry | None:
    """Return the melitta_barista config entry by id, or None if unknown."""
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        return None
    return entry


def _resolve_client(hass: HomeAssistant, entry_id: str):
    """Return the live machine client for an entry, or None."""
    entry = _resolve_entry(hass, entry_id)
    if entry is None:
        return None
    return getattr(entry, "runtime_data", None)


def _enum_name(value, name_map: dict[int, str]) -> str | None:
    """Look up a human-readable name for an integer enum value."""
    if value is None:
        return None
    try:
        return name_map.get(int(value))
    except (TypeError, ValueError):
        return None


def _process_name(value: int | None) -> str | None:
    """Reverse-lookup PROCESS_MAP (string→int) to give the string back."""
    if value is None:
        return None
    for name, code in PROCESS_MAP.items():
        if code == value:
            return name
    return None


def _send_versioned(connection, msg_id, data, *, schema_version: int = 1) -> None:
    """Send a WS result with the per-endpoint schema_version envelope.

    All `melitta_barista/*` responses ship `schema_version` starting in
    0.67.0; consumers pin against this per-endpoint version to detect
    breaking changes without forcing a bump of the integration-wide
    API_VERSION. Default is 1 — bump only when an endpoint's response
    shape changes in a non-additive way.
    """
    connection.send_result(msg_id, {"schema_version": schema_version, **data})


# ── /status ──────────────────────────────────────────────────────────────


def _build_status_payload(client) -> dict[str, Any]:
    """Build the JSON-friendly status snapshot consumed by the Status tab.

    The nested ``status`` dict also feeds the brew wizard's completion
    polling: ``is_brewing`` (process == PRODUCT) and
    ``awaiting_confirmation`` (manipulation is a prompt the user must
    acknowledge). Additions must stay backward-compatible — panel cards
    pin against schema_version 1 of this payload.
    """
    if client is None:
        return {"available": False}

    status = display_status(client)
    caps = client.capabilities
    machine_type = client.machine_type

    payload: dict[str, Any] = {
        "available": True,
        "address": client.address,
        "connected": client.connected,
        "firmware": client.firmware_version,
        "features": (
            {"name": client.features.name, "raw": int(client.features)}
            if client.features is not None
            else None
        ),
        "dis": dict(client.dis_info) if client.dis_info else None,
        "machine_type": machine_type.name if machine_type is not None else None,
        "model": (
            MACHINE_MODEL_NAMES.get(int(machine_type))
            if machine_type is not None and int(machine_type) in MACHINE_MODEL_NAMES
            else None
        ),
        "capabilities": (
            {
                "model_name": caps.model_name,
                "family_key": caps.family_key,
                "my_coffee_slots": caps.my_coffee_slots,
            }
            if caps is not None
            else None
        ),
        "last_handshake_at": getattr(client, "_last_handshake_at", None),
        "active_profile": client.active_profile,
        "selected_recipe": (
            int(client.selected_recipe) if client.selected_recipe is not None else None
        ),
        "total_cups": client.total_cups,
        "cup_counters": dict(client.cup_counters) if client.cup_counters else {},
    }

    if status is not None:
        payload["status"] = {
            "process": status.process.name if status.process is not None else None,
            "sub_process": (
                status.sub_process.name if status.sub_process is not None else None
            ),
            "manipulation": (
                status.manipulation.name if status.manipulation is not None else None
            ),
            "info_messages": int(status.info_messages),
            "bean_notices": list(status.bean_notices),
            "progress": status.progress,
            # Wizard completion-detection fields (additive, 0.89):
            # is_brewing tracks the PRODUCT process (brand parse_status
            # normalizes per-family raw codes into MachineProcess), and
            # awaiting_confirmation mirrors the awaiting_confirmation
            # binary sensor so the wizard can surface machine prompts.
            "is_brewing": bool(client.status.is_brewing),
            "awaiting_confirmation": client.status.manipulation in PROMPT_MANIPULATIONS,
        }
        if status.process_label_key:
            payload["status"]["process_label_key"] = status.process_label_key
    else:
        payload["status"] = None

    return payload


@callback
def _ws_status(hass: HomeAssistant, connection, msg) -> None:
    """Return a snapshot of the requested machine's runtime state."""
    client = _resolve_client(hass, msg["entry_id"])
    _send_versioned(connection, msg["id"], _build_status_payload(client))


# ── /ui_contract — UI Contract v1 (docs/UI_CONTRACT.md §2.2) ────────────


@callback
def _ws_ui_contract(hass: HomeAssistant, connection, msg) -> None:
    """Serve the UI Contract v1 document for one config entry.

    Read-only, not admin-gated (same class as /status): it exposes
    nothing that isn't already visible through entity states/attributes.
    Pure in-memory read of `entry.runtime_data` — no DB, no BLE. Errors
    (all client-retriable per docs/UI_CONTRACT.md §2.3):
    `entry_not_found` (no such entry), `client_not_ready` (entry has no
    live client), `contract_not_ready` (client exists but has no
    MachineCapabilities yet — no successful handshake).
    """
    entry = _resolve_entry(hass, msg["entry_id"])
    if entry is None:
        connection.send_error(
            msg["id"], "entry_not_found",
            f"Unknown entry_id={msg['entry_id']}",
        )
        return
    client = getattr(entry, "runtime_data", None)
    if client is None:
        connection.send_error(
            msg["id"], "client_not_ready",
            f"Entry {msg['entry_id']} has no live client yet",
        )
        return
    try:
        contract = build_ui_contract(entry, client)
    except ContractNotReadyError as exc:
        connection.send_error(msg["id"], "contract_not_ready", str(exc))
        return
    _send_versioned(connection, msg["id"], contract)


# ── /i18n — machine-domain UI strings (docs/UI_CONTRACT.md §6.3) ─────────

# Asset directory holding the flat {key: string} locale maps (§6.3.3).
# Module-level so tests can point the loader at a fixture directory.
_UI_STRINGS_DIR = pathlib.Path(__file__).parent / "ui_strings"

# The served key domains (§6.3.1; `settings` and `sommelier` added by the
# 0.93 amendment, §9.1.4/§9.2.5; `wizard` — the brew-guide vocabulary — by
# the 0.94 amendment, §6.3.7). Unknown requested domains are ignored;
# an omitted `domains` parameter serves all of them — which is how the
# shipped clients fetch, so their responses grow additively with new
# domains (§5.2 rule 10; safe via unknown-key tolerance).
_I18N_DOMAINS = frozenset({
    "status", "values", "recipes", "actions", "settings", "sommelier",
    "wizard",
})

# Plausible locale tags only — the locale is caller input used to build
# a filename, so anything else (path separators, dots) resolves to en.
_I18N_LOCALE_RE = re.compile(r"^[A-Za-z0-9_-]{1,35}$")


def _read_ui_strings_file(locale: str) -> dict[str, str] | None:
    """Read one `ui_strings/<locale>.json` flat map, or None if unusable.

    Executor-only (blocking file I/O). A missing file is the normal
    "locale not shipped" signal; a malformed one is logged and treated
    the same so a bad asset can never break the endpoint.
    """
    path = _UI_STRINGS_DIR / f"{locale}.json"
    try:
        with path.open(encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        _LOGGER.warning("Unreadable ui_strings asset: %s", path)
        return None
    if not isinstance(data, dict):
        _LOGGER.warning("ui_strings asset is not a flat map: %s", path)
        return None
    return {
        str(key): value for key, value in data.items() if isinstance(value, str)
    }


def _load_ui_strings(requested_locale: str) -> tuple[str, dict[str, str]]:
    """Resolve a locale against ui_strings/ and return (resolved, merged map).

    Executor-only. Resolution chain per §6.3.1: exact match → base
    language (``de-DE`` → ``de``) → ``en``. The winning locale file is
    overlaid en-first (§6.3.3), so every key a sparse locale lacks is
    served in English — per key, not per fetch.
    """
    candidates: list[str] = []
    if _I18N_LOCALE_RE.match(requested_locale):
        candidates.append(requested_locale)
        base = re.split(r"[-_]", requested_locale, maxsplit=1)[0].lower()
        if base and base not in candidates:
            candidates.append(base)

    en_map = _read_ui_strings_file("en") or {}
    for candidate in candidates:
        if candidate == "en":
            break
        overlay = _read_ui_strings_file(candidate)
        if overlay is not None:
            return candidate, {**en_map, **overlay}
    return "en", en_map


@websocket_api.websocket_command({
    vol.Required("type"): "melitta_barista/i18n/get",
    vol.Required("locale"): str,
    vol.Optional("domains"): [str],
})
@websocket_api.async_response
async def _ws_i18n_get(hass: HomeAssistant, connection, msg) -> None:
    """Serve machine-domain display strings (UI Contract v2, §6.3).

    Not entry-scoped — the strings are machine-independent — and not
    admin-gated (informational, same class as `ui_contract/get`). The
    locale file is read once per resolved locale on the executor and the
    merged en-overlay map is cached in `hass.data[DOMAIN]` for the life
    of the install (the assets are immutable between upgrades, and an
    upgrade restarts HA). `strings_version` is the integration manifest
    version — the client-side cache axis for these strings (§6.3.2) —
    read from the setup-time stash `hass.data[DOMAIN]["ui_strings_version"]`
    written by `async_setup_entry` before WS registration (§9.2.2 — the
    former lazy `async_get_integration` fallback was removed per the
    §5.1 single-source rule).
    """
    domain_data = hass.data.setdefault(DOMAIN, {})
    cache: dict[str, dict[str, str]] = domain_data.setdefault(
        "ui_strings_cache", {}
    )
    resolution: dict[str, str] = domain_data.setdefault(
        "ui_strings_resolution", {}
    )

    requested = msg["locale"]
    resolved = resolution.get(requested)
    if resolved is None or resolved not in cache:
        resolved, merged = await hass.async_add_executor_job(
            _load_ui_strings, requested
        )
        resolution[requested] = resolved
        cache[resolved] = merged
    strings = cache[resolved]

    domains = msg.get("domains")
    if domains is not None:
        wanted = {domain for domain in domains if domain in _I18N_DOMAINS}
        strings = {
            key: value
            for key, value in strings.items()
            if key.split(".", 1)[0] in wanted
        }

    strings_version = domain_data.get("ui_strings_version", "unknown")

    _send_versioned(connection, msg["id"], {
        "locale": requested,
        "resolved_locale": resolved,
        "strings_version": strings_version,
        "strings": strings,
    })


# ── ui_strings preload — the server-side render path ─────────────────────
#
# The two helpers below are the ONLY sanctioned way for non-WS code to read
# machine-domain display strings. They are purely additive: `_load_ui_strings`
# and `_ws_i18n_get` above are untouched, and the maps they populate are the
# very same `hass.data[DOMAIN]` caches the WS handler uses, so a preload also
# warms the endpoint for free.
#
# Why they exist: the `event` platform renders its narration `description`
# server-side, inside a BLE status callback. That path may not block, and
# `_load_ui_strings` is blocking file I/O. So the map is read once per locale
# at setup (executor) and afterwards reached by pure dict lookups.


async def async_preload_ui_strings(
    hass: HomeAssistant, requested_locale: str
) -> str:
    """Warm the ui_strings cache for one locale on the executor; return the resolved tag.

    Does exactly what `_ws_i18n_get` does on a cache miss, so the two share
    one cache and one resolution table. Cheap and idempotent on a hit — no
    executor hop, no file read — which is what makes it safe to call again
    from the `core_config_updated` listener.

    Keying, spelled out because it is easy to get backwards: the
    `ui_strings_resolution` map goes **requested → resolved** tag, and
    `ui_strings_cache` is keyed by the **resolved** tag. Two spellings of the
    same locale (`de`, `de-DE`) therefore share one merged map.
    """
    domain_data = hass.data.setdefault(DOMAIN, {})
    cache: dict[str, dict[str, str]] = domain_data.setdefault(
        "ui_strings_cache", {}
    )
    resolution: dict[str, str] = domain_data.setdefault(
        "ui_strings_resolution", {}
    )

    resolved = resolution.get(requested_locale)
    if resolved is not None and resolved in cache:
        return resolved

    resolved, merged = await hass.async_add_executor_job(
        _load_ui_strings, requested_locale
    )
    resolution[requested_locale] = resolved
    cache[resolved] = merged
    return resolved


@callback
def get_cached_ui_strings(
    hass: HomeAssistant, requested_locale: str
) -> Mapping[str, str] | None:
    """Return the already-merged ui_strings map for a locale, or None if cold.

    Two dict lookups and no I/O, so it is safe on the event loop and inside a
    BLE callback. Returns the en-overlaid merged map (§6.3.3), which is what
    the narration renderer wants for `recipes.name.*` / `status.manipulation.*`
    lookups. A `None` means nobody preloaded this locale — callers must treat
    that as "no narration", never as an error, and never fall back to reading
    the asset themselves.
    """
    domain_data = hass.data.get(DOMAIN) or {}
    resolution = domain_data.get("ui_strings_resolution") or {}
    resolved = resolution.get(requested_locale)
    if resolved is None:
        return None
    cache = domain_data.get("ui_strings_cache") or {}
    return cache.get(resolved)


# ── /vocab — sommelier enum vocabulary (docs/UI_CONTRACT.md §9.2) ────────


@callback
def _ws_vocab_get(hass: HomeAssistant, connection, msg) -> None:
    """Serve the sommelier enum vocabulary (UI Contract v3, §9.2).

    Deliberately named `melitta_barista/vocab/get`, OUTSIDE the
    all-`require_admin` `sommelier/*` namespace: it lives in the
    machine-independent constant-data lane beside `i18n/get`, where
    `admin=False` is the lane norm (§9.2.2). The gating is intentional
    — constant, non-sensitive enum data, same auth class as `i18n/get`;
    a future security pass must NOT "fix" it to require_admin (that
    would break non-admin sommelier screens; the write/brew commands
    stay admin-gated, §9.2.6.6).

    Not entry-scoped and machine-independent by construction: sommelier
    UIs (bean library, profile editor) legitimately run with no machine
    connected, so this must never require a ready client. Sync pure
    read; `strings_version` — the client cache axis (§9.2.2) — comes
    from the setup-time stash, so a first-call-of-the-session fetch can
    never cache vocab under an unresolved version.
    """
    from .sommelier_api import build_sommelier_vocab  # noqa: PLC0415 — sommelier_api imports panel_api at module level

    strings_version = hass.data.get(DOMAIN, {}).get(
        "ui_strings_version", "unknown"
    )
    _send_versioned(connection, msg["id"], {
        "strings_version": strings_version,
        "vocab": build_sommelier_vocab(),
    })


# ── /diagnostics ────────────────────────────────────────────────────────


def _recent_frames(client) -> list[dict]:
    """Render verified replies on their final notification, retaining raw previews."""
    rows = []
    for frame in getattr(client, "_recent_frames", []):
        row = dict(frame)
        decoded = []
        for reply in row.pop("_replies", ()):
            if "wire_size" in reply:
                reply = dict(reply)
                row["wire_size"] = reply.pop("wire_size")
            if reply["cmd"] == "HC":
                identity = configured_recipe_identity(reply["recipe_type"]) or {}
                decoded.append({
                    **reply, "name": identity.get("name"), "name_key": identity.get("name_key"),
                    "components": [
                        {**c, "process": _process_name(c["process_code"]), "shots": _SHOTS_NAMES.get(c["shots_code"])}
                        for c in reply["components"]
                    ],
                })
                continue
            if reply["cmd"] != "HX":
                decoded.append(reply)
                continue
            data = bytes.fromhex(reply["hex"])
            native = client.brand.parse_status(reply["family"], data, status_profile_key=reply["profile"])
            status = display_status(client, native)
            layout = ">hhhh" if client.brand.brand_slug == "nivona" else ">hhBBh"
            decoded.append({
                "cmd": "HX", "codes": list(struct.unpack(layout, data)),
                "process": status.process.name if status.process is not None else None,
                "phase": status.sub_process.name if status.sub_process is not None else None,
                "care": status.maintenance_label, "message": status.message_key,
                "action": status.manipulation.name if status.manipulation else None,
                "info": [flag.name for flag in type(status.info_messages) if status.info_messages & flag],
                "progress": status.progress, "local": status is not native,
            })
        if decoded:
            row["decoded"] = decoded
        rows.append(row)
    return rows


@callback
def _ws_diagnostics(hass: HomeAssistant, connection, msg) -> None:
    """Return diagnostic snapshot: recent errors, recent frames, transport info."""
    entry = _resolve_entry(hass, msg["entry_id"])
    client = getattr(entry, "runtime_data", None) if entry else None
    if client is None or entry is None:
        _send_versioned(connection, msg["id"], {"available": False})
        return

    # Best-effort transport detection: an ESPHome BLE proxy device's
    # `details` dict carries `source` set to the proxy's MAC; a local
    # adapter advertisement either has no source or it's hci0.
    proxy = "unknown"
    ble_device = getattr(client, "_ble_device", None)
    details = getattr(ble_device, "details", None) if ble_device else None
    if isinstance(details, dict):
        source = details.get("source") or details.get("path")
        proxy = "remote" if source and ":" in str(source) else "local"

    sightings = async_scanner_sightings(hass, client.address)
    payload = {
        "available": True,
        "address": client.address,
        "brand": entry.data.get("brand"),
        "proxy": proxy,
        "debugger_available": debug_ws.available(entry),
        "debugger_model": getattr(client, "model_name", None),
        "bluetooth": bluetooth_observations(client, sightings),
        "scanner_names": {item.source: item.name for item in sightings},
        "poll_interval": getattr(client, "_poll_interval", None),
        "ble_connect_timeout": getattr(client, "_ble_connect_timeout", None),
        "frame_timeout": getattr(client, "_frame_timeout", None),
        "recent_errors": list(getattr(client, "_recent_errors", [])),
        "recent_frames": _recent_frames(client),
    }
    _send_versioned(connection, msg["id"], payload)


@callback
def _ws_diagnostics_clear(hass: HomeAssistant, connection, msg) -> None:
    """Clear the in-memory diagnostic ring buffers for the given entry."""
    client = _resolve_client(hass, msg["entry_id"])
    if client is None:
        connection.send_error(msg["id"], "not_found", "Unknown entry")
        return
    if hasattr(client, "_recent_errors"):
        client._recent_errors.clear()
    if hasattr(client, "_recent_frames"):
        client._recent_frames.clear()
    # LLM call buffer is domain-wide (cross-entry).
    _llm_call_buffer(hass).clear()
    _send_versioned(connection, msg["id"], {"cleared": True})


@callback
def _ws_diagnostics_llm_calls(hass: HomeAssistant, connection, msg) -> None:
    """Return the recent LLM calls (full prompt + response). Domain-wide."""
    _send_versioned(connection, msg["id"], {
        "llm_calls": list(_llm_call_buffer(hass)),
    })


# ── /recipes ────────────────────────────────────────────────────────────


def _component_to_dict(comp) -> dict[str, Any] | None:
    if comp is None:
        return None
    return {
        "process": _process_name(comp.process) or "none",
        "process_code": int(comp.process),
        "shots": _enum_name(comp.shots, _SHOTS_NAMES),
        "intensity": _enum_name(comp.intensity, _INTENSITY_NAMES),
        "aroma": _enum_name(comp.aroma, _AROMA_NAMES),
        "temperature": _enum_name(comp.temperature, _TEMPERATURE_NAMES),
        "blend": int(comp.blend),
        "portion_ml": int(comp.portion) * 5,
    }


def _recipe_to_dict(recipe_id: int, recipe, *, label: str | None = None) -> dict[str, Any]:
    """Serialise a MachineRecipe for the panel.

    `label` is optional context (e.g. DirectKey category name) supplied by the
    caller — `MachineRecipe` itself doesn't carry a name field. Each entry
    carries `icon`: the composition-derived IconSpec (UI Contract §2.1 lists
    WS `recipes/list` as an icon surface), `null` for empty slots.
    """
    name = label or RECIPE_NAMES.get(recipe_id)
    if recipe is None:
        return {"id": recipe_id, "name": name, "icon": None,
                "components": [None, None]}
    c1 = getattr(recipe, "component1", None)
    c2 = getattr(recipe, "component2", None)
    return {
        "id": recipe_id,
        "name": name,
        "type": int(getattr(recipe, "recipe_type", 0)),
        "icon": build_icon_spec([
            component_to_tokens(c1) if c1 is not None else None,
            component_to_tokens(c2) if c2 is not None else None,
        ]),
        "components": [
            _component_to_dict(c1),
            _component_to_dict(c2),
        ],
    }


@callback
def _ws_recipes_list(hass: HomeAssistant, connection, msg) -> None:
    """Return base and DirectKey recipes from the live client caches.

    Base recipes (IDs 200-223) come from the client-side base-recipe
    cache (``client.base_recipes``, UI Contract §7.1 Zone I-A0), which
    the post-connect preload fills; DirectKey recipes come from the
    per-profile cache. Since 0.93 every DirectKey row also carries its
    lower_snake ``category`` token (UI Contract §9.3.4, additive).
    Configured drink identity is additive metadata; legacy labels stay fixed.
    """
    client = _resolve_client(hass, msg["entry_id"])
    if client is None:
        connection.send_error(msg["id"], "not_found", "Unknown entry")
        return

    base_dict = getattr(client, "base_recipes", {}) or {}
    base_recipes = [
        _recipe_to_dict(recipe_id, base_dict[recipe_id])
        for recipe_id in sorted(base_dict.keys())
    ]

    profile_names = getattr(client, "_profile_names", {}) or {}
    directkey_dict = getattr(client, "_directkey_recipes", {}) or {}
    directkey = []
    for profile_id in sorted(directkey_dict.keys()):
        recipes = directkey_dict[profile_id]
        rows = []
        for cat_value in sorted(recipes.keys()):
            try:
                category = DirectKeyCategory(cat_value)
                label = category.name.replace("_", " ").title()
            except ValueError:
                category = None
                label = f"Category {cat_value}"
            ble_recipe_id = (
                get_directkey_id(profile_id, category)
                if category is not None
                else cat_value
            )
            row = _recipe_to_dict(
                ble_recipe_id, recipes[cat_value], label=label
            )
            # UI Contract §9.3.4 (v3, additive): every directkey row
            # carries its category token so clients stop duplicating the
            # (id - 302) % 10 math and the Title-case reverse maps. ""
            # for an out-of-enum category byte (same unknown convention
            # as Recipe.category, §3.3). The Title-case `name` labels
            # above stay frozen (§5.2 rule 8).
            row["category"] = (
                category.name.lower() if category is not None else ""
            )
            row["configured_recipe"] = configured_recipe_identity(
                getattr(recipes[cat_value], "recipe_type", None)
            )
            rows.append(row)
        directkey.append({
            "profile_id": profile_id,
            "profile_name": profile_names.get(profile_id, f"Profile {profile_id}"),
            "recipes": rows,
        })

    _send_versioned(connection, msg["id"], {
        "base_recipes": base_recipes,
        "directkey": directkey,
    })


# ── /producers + /beans (extends sommelier_db) ──────────────────────────


async def _async_get_db(hass: HomeAssistant):
    """Lazy-init the SommelierDB and ensure panel-side schema is present."""
    from .sommelier_api import _async_get_db as _sommelier_get_db  # noqa: PLC0415
    db = await _sommelier_get_db(hass)
    # Ensure panel-only tables exist — calling on each request is cheap and
    # avoids ordering coupling with sommelier_api's first call.
    await _ensure_panel_schema(db)
    return db


async def _ensure_panel_schema(db) -> None:
    """Create panel-only tables (producers, syrups, toppings, tags, prompts)
    if missing. Beans and milk tables are managed by sommelier_db.async_setup.

    Also runs idempotent column migrations for legacy DBs that pre-date the
    `available` flag on the additive tables (P4a).

    Runs under the DB's own lock (see `_write_lock`). It is reached from
    `_async_get_db`, i.e. from EVERY panel request including the read-only
    ones, and both `executescript` and the trailing `commit()` end whatever
    transaction is open on the shared connection — which, during a
    `sommelier_backup` replace-import, is that import's.
    """
    db_handle = db._db
    if db_handle is None:
        return
    async with _write_lock(db):
        await _ensure_panel_schema_locked(db_handle)


async def _ensure_panel_schema_locked(db_handle) -> None:
    """Body of `_ensure_panel_schema`, with the DB lock already held."""
    await db_handle.executescript("""
        CREATE TABLE IF NOT EXISTS producers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            country TEXT,
            website TEXT,
            notes TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS syrups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            brand TEXT,
            notes TEXT,
            available INTEGER NOT NULL DEFAULT 1,
            producer_id   INTEGER REFERENCES producers(id),
            variant       TEXT,
            flavor_notes  TEXT,
            composition   TEXT,
            attributes    TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS toppings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            brand TEXT,
            notes TEXT,
            available INTEGER NOT NULL DEFAULT 1,
            producer_id   INTEGER REFERENCES producers(id),
            variant       TEXT,
            flavor_notes  TEXT,
            composition   TEXT,
            attributes    TEXT,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS flavor_tags (
            name TEXT PRIMARY KEY,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS panel_prompts (
            slot TEXT PRIMARY KEY,
            template TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
    """)

    # Legacy-DB migration: ensure `available` column exists on additive tables.
    # On fresh DBs the CREATE above already includes it, so the PRAGMA check
    # short-circuits the ALTER.
    #
    # P8a R1 slice 1 extends this guard with the rich-field columns
    # (producer_id, variant, flavor_notes, composition, attributes) so that
    # legacy DBs created before P8a get migrated lazily on the next request.
    _additive_rich_columns = (
        ("producer_id", "INTEGER REFERENCES producers(id)"),
        ("variant", "TEXT"),
        ("flavor_notes", "TEXT"),
        ("composition", "TEXT"),
        ("attributes", "TEXT"),
    )
    for _additive_table in ("syrups", "toppings"):
        cursor = await db_handle.execute(
            f"PRAGMA table_info({_additive_table})"  # nosec B608
        )
        cols = {row[1] for row in await cursor.fetchall()}
        if "available" not in cols:
            await db_handle.execute(
                f"ALTER TABLE {_additive_table} "  # nosec B608
                "ADD COLUMN available INTEGER NOT NULL DEFAULT 1"
            )
        for _col_name, _col_type in _additive_rich_columns:
            if _col_name not in cols:
                # SQLite cannot ALTER ADD a column with a FK reference clause
                # that varies — but the literal in `_additive_rich_columns`
                # is a hardcoded whitelist, never user input.
                await db_handle.execute(
                    f"ALTER TABLE {_additive_table} "  # nosec B608
                    f"ADD COLUMN {_col_name} {_col_type}"
                )

    await db_handle.commit()


def _now_iso() -> str:
    from datetime import datetime, timezone  # noqa: PLC0415
    return datetime.now(timezone.utc).isoformat()


# ── raw-SQL write serialisation ─────────────────────────────────────────
#
# The panel owns five tables (producers, syrups, toppings, flavor_tags,
# panel_prompts) that `SommelierDB` has no methods for, so the handlers below
# reach through to `db._db` directly. Every one of those that WRITES has to
# take the DB's own lock: `sommelier_backup` runs its replace-import as one
# explicit transaction on that very connection, and an unlocked
# `execute(...) + commit()` landing at any `await` inside it COMMITs the
# import half-applied — after which the importer's rollback can only undo the
# tail, leaving a permanently half-replaced configuration.


def _write_lock(db):
    """The shared connection's write lock, for this module's raw `db._db` writes.

    `SommelierDB._lock` guards its own destructive methods; a raw write that
    skips it is invisible to the backup importer's transaction (see the
    `sommelier_backup` module docstring). Reads are deliberately not gated:
    they cannot commit anything, and serialising them would put every panel
    list behind a long import.
    """
    return db._lock


# producers ----------------------------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): "melitta_barista/producers/list"})
@websocket_api.async_response
async def _ws_producers_list(hass, connection, msg):
    """Return the list of coffee producers (name, country, website, notes)."""
    db = await _async_get_db(hass)
    cursor = await db._db.execute(
        "SELECT id, name, country, website, notes FROM producers ORDER BY name"
    )
    rows = await cursor.fetchall()
    _send_versioned(connection, msg["id"], {
        "producers": [
            {"id": r[0], "name": r[1], "country": r[2], "website": r[3], "notes": r[4]}
            for r in rows
        ],
    })


@websocket_api.websocket_command({
    vol.Required("type"): "melitta_barista/producers/add",
    vol.Required("name"): str,
    vol.Optional("country"): str,
    vol.Optional("website"): str,
    vol.Optional("notes"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def _ws_producers_add(hass, connection, msg):
    """Insert a producer row and return its new id."""
    db = await _async_get_db(hass)
    try:
        async with _write_lock(db):
            cursor = await db._db.execute(
                "INSERT INTO producers (name, country, website, notes, created_at) VALUES (?, ?, ?, ?, ?)",
                (msg["name"], msg.get("country"), msg.get("website"), msg.get("notes"), _now_iso()),
            )
            await db._db.commit()
        _send_versioned(connection, msg["id"], {"id": cursor.lastrowid})
    except Exception:
        _LOGGER.exception("producers/add failed")
        connection.send_error(msg["id"], "db_error", "Database operation failed")


@websocket_api.websocket_command({
    vol.Required("type"): "melitta_barista/producers/update",
    # NOTE: payload uses "producer_id" because HA's WS framework owns the
    # top-level "id" key (it's the message correlation id). A duplicate
    # `vol.Required("id"): int` here would silently update the wrong row
    # — see commit message for the full incident.
    vol.Required("producer_id"): int,
    vol.Optional("name"): str,
    vol.Optional("country"): str,
    vol.Optional("website"): str,
    vol.Optional("notes"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def _ws_producers_update(hass, connection, msg):
    """Patch the writable producer fields (name, country, website, notes)."""
    db = await _async_get_db(hass)
    fields = {k: msg[k] for k in ("name", "country", "website", "notes") if k in msg}
    if not fields:
        connection.send_error(msg["id"], "no_fields", "No fields to update")
        return
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    # Column names come from a whitelist literal on line 425; values
    # are bound via `?` placeholders — no user-controlled SQL fragment.
    async with _write_lock(db):
        await db._db.execute(
            f"UPDATE producers SET {set_clause} WHERE id = ?",  # nosec B608
            (*fields.values(), msg["producer_id"]),
        )
        await db._db.commit()
    _send_versioned(connection, msg["id"], {"updated": True})


@websocket_api.websocket_command({
    vol.Required("type"): "melitta_barista/producers/delete",
    vol.Required("producer_id"): int,
})
@websocket_api.require_admin
@websocket_api.async_response
async def _ws_producers_delete(hass, connection, msg):
    """Remove a producer row by `producer_id`."""
    db = await _async_get_db(hass)
    async with _write_lock(db):
        await db._db.execute("DELETE FROM producers WHERE id = ?", (msg["producer_id"],))
        await db._db.commit()
    _send_versioned(connection, msg["id"], {"deleted": True})


# beans/autofill -----------------------------------------------------------


async def _resolve_agent_id(hass, msg) -> str | None:
    """Pick the conversation agent: explicit msg arg > setting > HA default."""
    agent_id = msg.get("agent_id")
    if agent_id:
        return agent_id
    try:
        db = await _async_get_db(hass)
        settings = await db.async_get_settings()
        return settings.get("llm_agent_id") or None
    except Exception:  # noqa: BLE001
        return None


def _check_llm_agent(hass, agent_id):
    """Pre-flight for LLM-backed generation (issue #38).

    Returns None when the agent looks usable, else a ``(code, message)``
    pair for ``connection.send_error``. Without this check a missing
    agent silently fell through to the built-in Assist agent, whose
    non-JSON reply failed parsing and surfaced as an opaque error.

    Cases:
    - no agent chosen and no conversation entities besides the built-in
      Assist -> ``no_llm_agent`` (user needs an LLM integration first);
    - no agent chosen but LLM agents exist -> ``no_llm_agent_selected``
      (actionable: names them);
    - chosen ``conversation.*`` entity no longer exists ->
      ``llm_agent_missing``;
    - non-conversation ids (e.g. smartchain.*) can't be verified via the
      state machine and are trusted.
    """
    assist_ids = {"conversation.home_assistant"}
    if agent_id and agent_id not in ("homeassistant",):
        if agent_id.startswith("conversation."):
            if hass.states.get(agent_id) is None:
                return (
                    "llm_agent_missing",
                    f"The selected AI agent '{agent_id}' no longer exists "
                    "(its integration was removed or renamed). Pick another "
                    "agent in the panel Settings tab.",
                )
        return None
    llm_agents = [
        s for s in hass.states.async_all("conversation")
        if s.entity_id not in assist_ids
    ]
    if not llm_agents:
        return (
            "no_llm_agent",
            "The AI Sommelier needs a conversation/LLM integration "
            "(e.g. OpenAI Conversation, Google Generative AI, Ollama). "
            "None is installed in this Home Assistant — add one, then "
            "select it in the panel Settings tab.",
        )
    names = ", ".join(
        (s.attributes.get("friendly_name") or s.entity_id) for s in llm_agents[:5]
    )
    return (
        "no_llm_agent_selected",
        f"No AI agent is selected. Available agents: {names}. "
        "Pick one in the panel Settings tab (Settings -> AI agent).",
    )


def _llm_call_buffer(hass) -> deque:
    """Lazy-init the per-process LLM call ring buffer. Capped at 20 entries."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    buf = domain_data.get("recent_llm_calls")
    if buf is None:
        buf = deque(maxlen=20)
        domain_data["recent_llm_calls"] = buf
    return buf


def _record_llm_call(
    hass, *, slot: str, agent_id: str | None, prompt: str, raw: str,
    via: str, validation_errors: list | None,
) -> None:
    """Append one diagnostic entry. Truncated to keep memory bounded."""
    _llm_call_buffer(hass).append({
        "ts": time.time(),
        "slot": slot,
        "agent_id": agent_id or "",
        "prompt": prompt[:8000],   # full prompts can be enormous; cap.
        "prompt_len": len(prompt),
        "raw": (raw or "")[:8000],
        "raw_len": len(raw or ""),
        "via": via,
        "validation_errors": validation_errors or [],
    })


def _resolve_llm_timeout(settings: dict) -> float:
    """Effective LLM timeout in seconds (issue #38, local-model prefill).

    A local model can spend minutes prefilling the Sommelier's large
    prompt while answering short prompts in seconds — a fixed 60 s made
    generation impossible on such setups. Reads ``llm_timeout_s`` from
    the settings table, clamped to 10..600; malformed/absent values fall
    back to ``LLM_TIMEOUT``.
    """
    raw = (settings or {}).get("llm_timeout_s")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return LLM_TIMEOUT
    return max(10.0, min(600.0, value))


def _resolve_compact_prompt(settings: dict) -> bool:
    """Effective compact-prompt flag (issue #38 follow-up, local-model prefill).

    The second half of the local-LLM plan: besides a longer timeout, the
    user can opt into a much shorter Sommelier prompt (same JSON contract,
    roughly half the tokens) via the ``compact_prompt`` setting. The WS
    settings API stores string values, so "true"/"1"/"yes"/"on" (any case)
    count as enabled; anything else — including absence — means the full
    prompt, which stays the default.
    """
    raw = (settings or {}).get("compact_prompt")
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.strip().lower() in ("true", "1", "yes", "on")
    return False


async def _llm_call_text(
    hass, prompt: str, agent_id: str | None, ctx, *, timeout: float | None = None,
) -> str:
    """Single round-trip to the conversation agent; returns raw speech text.

    Bounded by ``LLM_TIMEOUT`` so a hung provider (outage, stuck local
    model) fails the WS request cleanly instead of leaving the panel's
    Generate button spinning forever. Each retry attempt inside
    `_structured_call` gets its own timeout window.
    """
    from homeassistant.components import conversation  # noqa: PLC0415
    if timeout is None:
        timeout = LLM_TIMEOUT
    try:
        result = await asyncio.wait_for(
            conversation.async_converse(
                hass,
                text=prompt,
                conversation_id=None,
                context=ctx,
                language=hass.config.language,
                agent_id=agent_id,
            ),
            timeout=timeout,
        )
    except asyncio.TimeoutError as err:
        raise RuntimeError(
            f"LLM request timed out after {timeout:.0f}s. "
            "The conversation agent did not respond in time."
        ) from err
    try:
        return result.response.speech["plain"]["speech"]
    except (AttributeError, KeyError, TypeError):
        return str(result)


async def _structured_call(
    hass, slot: str, fmt_vars: dict, agent_id: str | None, ctx,
    *, max_retries: int = 1, prebuilt_prompt: str | None = None,
) -> dict:
    """Hybrid structured-output call.

    Path A — when SmartChain ships an `async_generate_structured` helper and
    the user has selected a SmartChain agent, route the request through it
    so the provider's native JSON-Schema mode (OpenAI/Gemini/Anthropic
    tool-use/Ollama 0.5+) returns a strictly-typed object.

    Path B (fallback for any agent including the default HA Assist) — append
    the JSON Schema to the prompt as text, parse the LLM's reply, validate
    against the same pydantic model, and retry once with the validation
    errors as feedback if it fails.
    """
    smartchain = _try_smartchain_structured()
    try:
        _settings_db = await _async_get_db(hass)
        llm_timeout = _resolve_llm_timeout(await _settings_db.async_get_settings())
    except Exception:  # noqa: BLE001 — settings unavailable, use default
        llm_timeout = LLM_TIMEOUT
    model = RESPONSE_MODELS.get(slot)
    template = await _resolve_prompt(hass, slot)

    # The native (SmartChain) path takes the intent text without our
    # text-mode schema block; SmartChain enforces the schema natively.
    # When the caller pre-built the prompt (sommelier path that needs
    # the dynamic context inserted), use it as-is for the intent.
    if prebuilt_prompt is not None:
        intent = prebuilt_prompt
    else:
        try:
            intent = template.format(**fmt_vars)
        except (KeyError, IndexError):
            intent = template

    if smartchain is not None and model is not None and agent_id and "smartchain" in agent_id:
        try:
            obj = await smartchain(hass, schema=model, prompt=intent, agent_id=agent_id)
            payload = {
                "raw": "",
                "parsed": obj.model_dump() if hasattr(obj, "model_dump") else dict(obj),
                "validation_errors": [],
                "via": "smartchain_structured",
            }
            _record_llm_call(
                hass, slot=slot, agent_id=agent_id, prompt=intent,
                raw="", via="smartchain_structured", validation_errors=None,
            )
            return payload
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("SmartChain structured call failed, falling back: %s", exc)

    # Text path: append the JSON-Schema block to the (intent or prebuilt)
    # prompt and run the validate-and-retry loop.
    if prebuilt_prompt is not None:
        # When the caller assembled the prompt themselves, just bolt on the
        # schema block — no .format() is run on prebuilt_prompt.
        base_prompt = intent
        schema = _schema_for(slot)
        if schema is not None:
            import json as _json  # noqa: PLC0415
            base_prompt += (
                "\n\n--- RESPONSE FORMAT (DO NOT CHANGE) ---\n"
                "Reply with ONLY a JSON object that matches this JSON Schema. "
                "No prose, no markdown fences, no commentary.\n\n"
                f"{_json.dumps(schema, indent=2, ensure_ascii=False)}"
            )
    else:
        base_prompt = _assemble_prompt(slot, template, fmt_vars)

    last_errors: list | None = None
    raw = ""
    parsed: dict | None = None
    for attempt in range(max_retries + 1):
        prompt = base_prompt
        if last_errors and attempt > 0:
            import json as _json  # noqa: PLC0415
            prompt += (
                "\n\n--- PREVIOUS ATTEMPT FAILED VALIDATION ---\n"
                f"Errors: {_json.dumps(last_errors, ensure_ascii=False)}\n"
                "Re-emit a corrected JSON object matching the schema above."
            )
        raw = await _llm_call_text(hass, prompt, agent_id, ctx, timeout=llm_timeout)
        data = _parse_llm_json(raw)
        if data is None:
            last_errors = [{"loc": "<root>", "msg": "Response was not valid JSON"}]
            continue
        validated, errors = _validate_parsed(slot, data)
        if errors is None:
            parsed = validated
            last_errors = None
            break
        last_errors = errors
        parsed = data  # surface the unvalidated dict so UI can preview
    payload = {
        "raw": raw,
        "parsed": parsed,
        "validation_errors": last_errors or [],
        "via": "text_with_validation",
    }
    _record_llm_call(
        hass, slot=slot, agent_id=agent_id, prompt=base_prompt,
        raw=raw, via="text_with_validation",
        validation_errors=last_errors,
    )
    return payload


@websocket_api.websocket_command({
    vol.Required("type"): "melitta_barista/beans/autofill",
    vol.Required("brand"): str,
    vol.Required("product"): str,
    vol.Optional("website"): str,
    vol.Optional("agent_id"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def _ws_beans_autofill(hass, connection, msg):
    """Use an HA conversation agent to enrich a bean entry from brand+product.

    Hybrid path:
      - SmartChain native structured output when available (strict, no parse).
      - Otherwise: schema appended to the prompt + pydantic validation +
        one retry with validation errors as feedback.

    Returns: { raw, parsed, validation_errors, via }
      - `parsed` is the validated dict on success, the unvalidated dict when
        validation failed (so the UI can still preview), or null when the
        response wasn't even valid JSON.
      - `validation_errors` is empty on success.
      - `via` indicates which code path produced the result, useful for
        diagnostics.
    """
    # We pass the producer URL as a hint and let the model decide what to
    # do with it — agents with a web tool (browse/fetch) can follow the
    # link, others fall back to training data. Server-side HTML fetching
    # was tried (commit 40fae12) but the regex strip dragged in nav /
    # prices / banners that distracted the model more than the actual
    # product copy helped. Plain URL turned out cleaner.
    website = (msg.get("website") or "").strip()
    website_hint = (
        f"\n\nProducer page URL: {website}. If you have the ability to "
        "browse the web, prefer the page content over your training data; "
        "otherwise use it as a hint of what kind of product this is."
        if website else ""
    )
    fmt_vars = {
        "brand": msg["brand"],
        "product": msg["product"],
        "website_hint": website_hint,
    }
    agent_id = await _resolve_agent_id(hass, msg)

    try:
        result = await _structured_call(
            hass, "beans_autofill", fmt_vars, agent_id, connection.context(msg),
        )
    except Exception:  # noqa: BLE001
        _LOGGER.exception("beans/autofill conversation call failed")
        connection.send_error(
            msg["id"], "conversation_error", "LLM call failed; see HA logs"
        )
        return

    _send_versioned(connection, msg["id"], result)


# syrups/autofill + toppings/autofill -------------------------------------


def _make_autofill_handler(table: str):
    """Build a WS handler for ``melitta_barista/<table>/autofill``.

    Mirrors ``_ws_beans_autofill`` but for the additive tables (syrups /
    toppings). The handler takes
    ``{name, producer_id, variant?, website?, agent_id?}`` and routes the
    request through ``_structured_call`` against the ``<table>_autofill``
    slot (which is bound to ``AdditiveAutofillResult`` in
    ``RESPONSE_MODELS``).

    The producer's name (and website fallback) is resolved from
    ``producer_id`` via the ``producers`` table — keeping a single source
    of truth for the manufacturer identity. The FE may still pass
    ``website`` explicitly; when omitted, the producer URL stored
    alongside the producer row is used.

    ``variant_hint`` and ``website_hint`` are auto-built the same way as
    in beans/autofill: an empty string when not provided, an LLM-friendly
    fragment otherwise. This keeps the user-editable prompt template
    free of conditional logic.
    """
    slot = f"{table}_autofill"

    @websocket_api.websocket_command({
        vol.Required("type"): f"melitta_barista/{table}/autofill",
        vol.Required("name"): cv.string,
        vol.Required("producer_id"): int,
        vol.Optional("variant"): cv.string,
        vol.Optional("website"): cv.string,
        vol.Optional("agent_id"): cv.string,
    })
    @websocket_api.require_admin
    @websocket_api.async_response
    async def _ws_autofill(hass, connection, msg):
        """LLM-backed enrichment for a syrup / topping from name+producer.

        Same hybrid path as ``/beans/autofill`` (SmartChain native
        structured output when available, JSON-schema-in-prompt +
        pydantic validation otherwise). Returns
        ``{raw, parsed, validation_errors, via}`` via
        ``_send_versioned``.
        """
        db = await _async_get_db(hass)
        cursor = await db._db.execute(
            "SELECT name, website FROM producers WHERE id = ?",
            (msg["producer_id"],),
        )
        row = await cursor.fetchone()
        if row is None:
            connection.send_error(
                msg["id"],
                "producer_not_found",
                f"Producer {msg['producer_id']} not found",
            )
            return
        producer_name = row[0]
        producer_website = (row[1] or "").strip()

        variant = (msg.get("variant") or "").strip()
        variant_hint = f" (variant {variant!r})" if variant else ""
        # Prefer the explicit `website` override (front-end may have a
        # newer / variant-specific URL); fall back to the producer row's
        # website so the LLM gets a useful link by default.
        url = (msg.get("website") or "").strip() or producer_website
        website_hint = (
            f"\n\nProducer page URL: {url}. If you have the ability to "
            "browse the web, prefer the page content over your training data; "
            "otherwise use it as a hint of what kind of product this is."
            if url else ""
        )
        fmt_vars = {
            "name": msg["name"],
            "producer": producer_name,
            "variant": variant,
            "variant_hint": variant_hint,
            "website_hint": website_hint,
        }
        agent_id = await _resolve_agent_id(hass, msg)

        try:
            result = await _structured_call(
                hass, slot, fmt_vars, agent_id, connection.context(msg),
            )
        except Exception:  # noqa: BLE001
            _LOGGER.exception("%s/autofill conversation call failed", table)
            connection.send_error(
                msg["id"], "conversation_error", "LLM call failed; see HA logs"
            )
            return

        _send_versioned(connection, msg["id"], result)

    return _ws_autofill


_ws_syrups_autofill = _make_autofill_handler("syrups")
_ws_toppings_autofill = _make_autofill_handler("toppings")


# additives: syrups + toppings --------------------------------------------


def _make_additive_handlers(table: str):
    """Generate list/add/delete WS handlers for a given simple-additive table."""

    @websocket_api.websocket_command({
        vol.Required("type"): f"melitta_barista/{table}/list",
    })
    @websocket_api.async_response
    async def _ws_list(hass, connection, msg):
        """List rows from an additive table (syrups / toppings)."""
        import json as _json  # noqa: PLC0415

        db = await _async_get_db(hass)
        # `table` is bound at handler-factory call time to a literal
        # string ("syrups" / "toppings"), never user input.
        cursor = await db._db.execute(
            f"SELECT id, name, brand, notes, available, "  # nosec B608
            f"producer_id, variant, flavor_notes, composition, attributes "
            f"FROM {table} ORDER BY name"
        )
        rows = await cursor.fetchall()

        def _safe_json(raw):
            """Best-effort JSON decode; return None on NULL or invalid payload.

            Defensive: a row may have been hand-edited or written by an older
            client that stored a non-JSON string. We swallow the decode error
            rather than crashing the entire list response for one bad row.
            """
            if raw is None:
                return None
            try:
                return _json.loads(raw)
            except (ValueError, TypeError):
                return None

        _send_versioned(connection, msg["id"], {
            table: [
                {
                    "id": r[0],
                    "name": r[1],
                    "brand": r[2],
                    "notes": r[3],
                    # Defensive: NULL/missing -> available (legacy rows pre-default).
                    "available": bool(r[4]) if r[4] is not None else True,
                    "producer_id": r[5],
                    "variant": r[6],
                    "flavor_notes": _safe_json(r[7]),
                    "composition": r[8],
                    "attributes": _safe_json(r[9]),
                }
                for r in rows
            ],
        })

    @websocket_api.websocket_command({
        vol.Required("type"): f"melitta_barista/{table}/add",
        vol.Required("name"): str,
        vol.Optional("brand"): str,
        vol.Optional("notes"): str,
        # P8a R1 slice 1: rich-field catalogue (mirrors coffee_beans).
        vol.Optional("producer_id"): int,
        vol.Optional("variant"): vol.All(cv.string, vol.Length(max=120)),
        vol.Optional("flavor_notes"): [cv.string],
        vol.Optional("composition"): vol.All(cv.string, vol.Length(max=2000)),
        vol.Optional("attributes"): dict,
    })
    @websocket_api.require_admin
    @websocket_api.async_response
    async def _ws_add(hass, connection, msg):
        """Insert a row into an additive table; returns new id.

        JSON-typed columns (`flavor_notes`, `attributes`) are encoded to a TEXT
        payload before persistence so the read path can `json.loads` them back.
        Omitted params bind to NULL.
        """
        import json as _json  # noqa: PLC0415

        db = await _async_get_db(hass)
        flavor_notes = msg.get("flavor_notes")
        attributes = msg.get("attributes")
        async with _write_lock(db):
            cursor = await db._db.execute(
                f"INSERT INTO {table} "  # nosec B608
                "(name, brand, notes, created_at, producer_id, variant, "
                "flavor_notes, composition, attributes) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    msg["name"],
                    msg.get("brand"),
                    msg.get("notes"),
                    _now_iso(),
                    msg.get("producer_id"),
                    msg.get("variant"),
                    _json.dumps(flavor_notes) if flavor_notes is not None else None,
                    msg.get("composition"),
                    _json.dumps(attributes) if attributes is not None else None,
                ),
            )
            await db._db.commit()
        _send_versioned(connection, msg["id"], {"id": cursor.lastrowid})

    @websocket_api.websocket_command({
        vol.Required("type"): f"melitta_barista/{table}/delete",
        # See producers/delete — "id" collides with the WS message id.
        vol.Required("additive_id"): int,
    })
    @websocket_api.require_admin
    @websocket_api.async_response
    async def _ws_delete(hass, connection, msg):
        """Delete an additive row by `additive_id`."""
        db = await _async_get_db(hass)
        async with _write_lock(db):
            await db._db.execute(f"DELETE FROM {table} WHERE id = ?", (msg["additive_id"],))  # nosec B608
            await db._db.commit()
        _send_versioned(connection, msg["id"], {"deleted": True})

    return _ws_list, _ws_add, _ws_delete


_SYRUPS_HANDLERS = _make_additive_handlers("syrups")
_TOPPINGS_HANDLERS = _make_additive_handlers("toppings")


def _make_additive_update_handler(table: str):
    """Generate the update handler for an additive table."""

    @websocket_api.websocket_command({
        vol.Required("type"): f"melitta_barista/{table}/update",
        # See producers/update — "id" collides with the WS message id.
        vol.Required("additive_id"): int,
        vol.Optional("name"): str,
        vol.Optional("brand"): str,
        vol.Optional("notes"): str,
        vol.Optional("available"): bool,
        # P8a R1 slice 1: rich-field patches.
        vol.Optional("producer_id"): int,
        vol.Optional("variant"): vol.All(cv.string, vol.Length(max=120)),
        vol.Optional("flavor_notes"): [cv.string],
        vol.Optional("composition"): vol.All(cv.string, vol.Length(max=2000)),
        vol.Optional("attributes"): dict,
    })
    @websocket_api.require_admin
    @websocket_api.async_response
    async def _ws_update(hass, connection, msg):
        """Patch the writable additive fields.

        Now covers the P8a rich-field set on top of the original
        (name, brand, notes, available) patches. JSON-typed columns
        (`flavor_notes`, `attributes`) are encoded to TEXT before writing;
        `attributes` is replaced as a full object (not merged), per the
        documented semantics in the catalogue spec.
        """
        import json as _json  # noqa: PLC0415

        db = await _async_get_db(hass)
        fields: dict[str, object] = {
            k: msg[k]
            for k in (
                "name", "brand", "notes",
                "producer_id", "variant", "flavor_notes",
                "composition", "attributes",
            )
            if k in msg
        }
        if "available" in msg:
            # SQLite stores bool as INTEGER 0/1.
            fields["available"] = 1 if msg["available"] else 0
        # JSON-encode list/dict fields after the dict has been assembled so
        # the "no_fields" check below still counts them towards "any patch".
        if "flavor_notes" in fields:
            fields["flavor_notes"] = _json.dumps(fields["flavor_notes"])
        if "attributes" in fields:
            fields["attributes"] = _json.dumps(fields["attributes"])
        if not fields:
            connection.send_error(msg["id"], "no_fields", "No fields to update")
            return
        set_clause = ", ".join(f"{k} = ?" for k in fields)
        # Column names come from a whitelist literal above; `table`
        # is a closure-captured literal — no user SQL fragment.
        async with _write_lock(db):
            await db._db.execute(
                f"UPDATE {table} SET {set_clause} WHERE id = ?",  # nosec B608
                (*fields.values(), msg["additive_id"]),
            )
            await db._db.commit()
        _send_versioned(connection, msg["id"], {"updated": True})

    return _ws_update


_SYRUPS_UPDATE = _make_additive_update_handler("syrups")
_TOPPINGS_UPDATE = _make_additive_update_handler("toppings")


def _make_additive_set_available_handler(table: str):
    """Generate the set_available convenience handler for an additive table.

    Toggles the catalogue row's `available` flag. As of P4b the Sommelier
    prompt reads the catalogue directly via `async_get_pantry_extras`, so
    this handler no longer mirrors into `user_extras`.
    """

    @websocket_api.websocket_command({
        vol.Required("type"): f"melitta_barista/{table}/set_available",
        # See producers/update — "id" collides with the WS message id.
        vol.Required("additive_id"): int,
        vol.Required("available"): bool,
    })
    @websocket_api.require_admin
    @websocket_api.async_response
    async def _ws_set_available(hass, connection, msg):
        """Toggle the catalogue row's `available` flag."""
        db = await _async_get_db(hass)
        # `table` is a closure-captured literal ("syrups" / "toppings").
        cursor = await db._db.execute(
            f"SELECT id FROM {table} WHERE id = ?",  # nosec B608
            (msg["additive_id"],),
        )
        if await cursor.fetchone() is None:
            connection.send_error(msg["id"], "not_found", "Additive not found")
            return
        flag = 1 if msg["available"] else 0
        async with _write_lock(db):
            await db._db.execute(
                f"UPDATE {table} SET available = ? WHERE id = ?",  # nosec B608
                (flag, msg["additive_id"]),
            )
            await db._db.commit()
        _send_versioned(connection, msg["id"], {"updated": True})

    return _ws_set_available


_SYRUPS_SET_AVAILABLE = _make_additive_set_available_handler("syrups")
_TOPPINGS_SET_AVAILABLE = _make_additive_set_available_handler("toppings")


# tags --------------------------------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): "melitta_barista/tags/list"})
@websocket_api.async_response
async def _ws_tags_list(hass, connection, msg):
    """Return the union of explicit flavor_tags + tags ever used by any bean."""
    db = await _async_get_db(hass)
    cursor = await db._db.execute("SELECT name FROM flavor_tags ORDER BY name")
    explicit = {row[0] for row in await cursor.fetchall()}
    # also pick up anything currently referenced by beans so the autofill
    # results stay in sync without an extra registration step
    cursor = await db._db.execute(
        "SELECT flavor_notes FROM coffee_beans WHERE flavor_notes IS NOT NULL"
    )
    import json as _json  # noqa: PLC0415
    for (raw,) in await cursor.fetchall():
        try:
            arr = _json.loads(raw)
            if isinstance(arr, list):
                for tag in arr:
                    if isinstance(tag, str) and tag:
                        explicit.add(tag)
        except (TypeError, ValueError):
            continue
    _send_versioned(connection, msg["id"], {"tags": sorted(explicit)})


@websocket_api.websocket_command({
    vol.Required("type"): "melitta_barista/tags/add",
    vol.Required("name"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def _ws_tags_add(hass, connection, msg):
    """Upsert a flavor tag so it shows up in the bean tag chip list."""
    name = msg["name"].strip()
    if not name:
        connection.send_error(msg["id"], "empty", "Tag name is empty")
        return
    db = await _async_get_db(hass)
    async with _write_lock(db):
        await db._db.execute(
            "INSERT OR IGNORE INTO flavor_tags (name, created_at) VALUES (?, ?)",
            (name, _now_iso()),
        )
        await db._db.commit()
    _send_versioned(connection, msg["id"], {"name": name})


@websocket_api.websocket_command({
    vol.Required("type"): "melitta_barista/tags/delete",
    vol.Required("name"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def _ws_tags_delete(hass, connection, msg):
    """Remove an explicit flavor tag (beans referencing it keep the tag string)."""
    db = await _async_get_db(hass)
    async with _write_lock(db):
        await db._db.execute("DELETE FROM flavor_tags WHERE name = ?", (msg["name"],))
        await db._db.commit()
    _send_versioned(connection, msg["id"], {"deleted": True})


# prompts + structured output --------------------------------------------

# User-editable "intent" portion of the prompt — purely describes WHAT we want.
# The strict schema block is auto-appended in _assemble_prompt() so users can
# customise the request without accidentally breaking the response shape.
DEFAULT_PROMPTS: dict[str, str] = {
    "beans_autofill": (
        "You are a coffee specialist. Describe the product {product!r} "
        "made by producer {brand!r}: its roast level, bean blend, "
        "origin, the country the beans come from, characteristic flavor "
        "notes, and a short brewing recommendation. NEVER invent facts: "
        "if you can't determine a field, set origin_country to \"Unknown\" "
        "and flavor_notes to a single-element list with the producer's "
        "most likely flavour family. Be concise and accurate.{website_hint}"
    ),
    "syrups_autofill": (
        "You are a flavour expert. Describe {name!r} made by producer "
        "{producer!r}{variant_hint} for use in coffee drinks: dominant "
        "flavor notes, the syrup's composition (sweetener type, key "
        "ingredients), and a set of attribute flags applicable to it "
        "(e.g. \"sugar_free\", \"vegan\", \"lactose_free\", "
        "\"gluten_free\"). NEVER invent facts: if you can't determine a "
        "field, return an empty list for flavor_notes, empty string for "
        "composition, or an empty object for attributes. Be concise and "
        "accurate.{website_hint}"
    ),
    "toppings_autofill": (
        "You are a flavour expert. Describe {name!r} made by producer "
        "{producer!r}{variant_hint} for use on coffee drinks: dominant "
        "flavor notes, the topping's composition (key ingredients, dairy "
        "/ nut origin), and a set of attribute flags applicable to it "
        "(e.g. \"vegan\", \"lactose_free\", \"gluten_free\", \"nut_free\"). "
        "NEVER invent facts: if you can't determine a field, return an "
        "empty list for flavor_notes, empty string for composition, or "
        "an empty object for attributes. Be concise and accurate.{website_hint}"
    ),
    "sommelier_intro": (
        "You are an expert barista and coffee sommelier. Generate exactly "
        "{count} unique coffee recipes for a bean-to-cup smart coffee machine. "
        "Use the available beans, milk, time of day, weather, and any "
        "preferences provided in the context below. Be creative but practical: "
        "every recipe must be brewable on the configured machine."
    ),
}


# Placeholders each slot supports — surfaced via /prompts/list so the panel
# can render an inline help block telling users which substitutions are
# available without making them grep the source.
PROMPT_PLACEHOLDERS: dict[str, list[dict[str, str]]] = {
    "beans_autofill": [
        {"name": "brand", "desc": "Producer name (e.g. Lavazza)"},
        {"name": "product", "desc": "Bean / blend name (e.g. Crema e Aroma)"},
        {"name": "website_hint",
         "desc": "Auto-built fragment mentioning the producer URL when "
                 "configured, empty otherwise. The model decides whether "
                 "to fetch it (only agents with web-tools can)."},
    ],
    "syrups_autofill": [
        {"name": "name", "desc": "Product name (e.g. Vanilla, Cinnamon)"},
        {"name": "producer", "desc": "Producer / brand name (e.g. Monin, Torani)"},
        {"name": "variant_hint",
         "desc": "Auto-built fragment mentioning the variant if set, empty otherwise."},
        {"name": "website_hint",
         "desc": "Auto-built fragment mentioning the producer URL when "
                 "configured (see beans_autofill)."},
    ],
    "toppings_autofill": [
        {"name": "name", "desc": "Product name (e.g. Vanilla, Cinnamon)"},
        {"name": "producer", "desc": "Producer / brand name (e.g. Monin, Torani)"},
        {"name": "variant_hint",
         "desc": "Auto-built fragment mentioning the variant if set, empty otherwise."},
        {"name": "website_hint",
         "desc": "Auto-built fragment mentioning the producer URL when "
                 "configured (see beans_autofill)."},
    ],
    "sommelier_intro": [
        {"name": "count", "desc": "Number of recipes to generate (1–5)"},
    ],
}


# Pydantic models declare the exact response shape per slot. They serve two
# purposes: they emit JSON Schema (appended to the prompt verbatim so the LLM
# sees the exact contract) and they validate the parsed response. When the
# model rejects the data we retry once with the validation errors as feedback.
class AdditiveAutofillResult(BaseModel):
    """Schema for syrup/topping LLM autofill responses.

    Mirrors `BeanAutofillResult` in spirit: the LLM is asked to fill
    in tasting notes, composition, and an optional flat key/value
    attribute map. Required-list semantics (no defaults) surface
    incomplete responses instead of accepting silent NULLs. The LLM
    is told to use empty list / empty dict / empty string only when
    it truly has no information.
    """

    flavor_notes: list[str] = Field(min_length=1)
    composition: str = ""
    attributes: dict[str, bool] = Field(default_factory=dict)
    variant: str = ""


class BeanAutofillResult(BaseModel):
    """Strict schema for the beans autofill LLM response.

    `origin_country` and `flavor_notes` are required (no defaults) so
    the validator surfaces the gap to the user instead of silently
    accepting incomplete responses. The LLM is told to use the literal
    string "Unknown" for `origin_country` and an empty array for
    `flavor_notes` only if it truly has no information — that way the
    UI can flag the result as low-confidence rather than auto-filling
    a wrong value.
    """

    roast: Literal["light", "medium", "medium_dark", "dark"]
    bean_type: Literal["arabica", "arabica_robusta", "robusta"]
    origin: Literal["single_origin", "blend"]
    origin_country: str = Field(min_length=1)
    flavor_notes: list[str] = Field(min_length=1)
    composition: str = ""
    brewing_recommendation: str = ""


class RecipeComponent(BaseModel):
    """One component of a generated freestyle recipe."""

    process: Literal["coffee", "milk", "water", "none"] = "none"
    intensity: Literal["very_mild", "mild", "medium", "strong", "very_strong"] = "medium"
    aroma: Literal["standard", "intense"] = "standard"
    temperature: Literal["cold", "normal", "high"] = "normal"
    shots: Literal["none", "one", "two", "three"] = "none"
    portion_ml: int = Field(default=0, ge=0, le=250)


class RecipeExtras(BaseModel):
    """Optional add-ins suggested by the sommelier."""

    ice: bool = False
    syrup: str | None = None
    topping: str | None = None
    liqueur: str | None = None
    instruction: str | None = None


class RecipeStep(BaseModel):
    """One ordered preparation step with explicit dosage.

    `action` is a short imperative ("Brew espresso", "Add syrup",
    "Pour foamed milk"). `ingredient` names what is being added /
    used. `amount` + `unit` give the dosage (e.g. 15 + "ml", 2 +
    "scoops"). `notes` carries timing or technique hints. `phase`
    tags the step's lifecycle: "pre" (before machine starts), "during"
    (machine action or concurrent manual step, default), or "post"
    (after machine finishes). The whole list gives the user a full
    recipe — what to do before, during, and after the machine brew.
    """

    order: int = Field(ge=1)
    action: str = Field(min_length=1)
    phase: Literal["pre", "during", "post"] = "during"
    ingredient: str | None = None
    amount: float | None = None
    unit: str | None = None
    notes: str | None = None


class MachinePhase(BaseModel):
    """One machine-executed phase of a multi-phase recipe.

    `component` describes what the machine does (the freestyle parameters).
    `user_action_before` is a list of pre-phase manual steps the user must
    perform — taking a cup, adding ice, frothing milk by hand, etc.
    For single-phase recipes (the vast majority), `user_action_before` is
    typically empty; for two-phase layered drinks it carries the inter-phase
    instruction. P2a fills `user_action_before` from LLM output as-is; the
    Brewing Wizard (P2b) consumes it to drive the inter-phase UI.
    """

    component: RecipeComponent
    user_action_before: list[RecipeStep] = Field(default_factory=list)


class GeneratedRecipe(BaseModel):
    """One generated sommelier recipe — what the LLM must return."""

    name: str = Field(min_length=1)
    description: str = ""
    # "Why this recipe?" — one sentence, in the user's language, linking
    # the pick to the stated mood/occasion/weather/beans. Rendered by the
    # panel's collapsible Why? expander on the recipe card.
    reasoning: str = ""
    blend: Literal[0, 1] = 1
    machine_phases: list[MachinePhase] = Field(min_length=1, max_length=2)
    # `steps` is the new full preparation sequence with dosages —
    # required so the user always sees what to do beyond the
    # machine portion. `extras` is kept as a quick summary of
    # add-ins for backwards compat with stored recipes.
    steps: list[RecipeStep] = Field(min_length=1)
    extras: RecipeExtras = Field(default_factory=lambda: RecipeExtras())
    cup_type: str | None = None
    estimated_caffeine: Literal["none", "low", "medium", "high"] | None = None
    calories_approx: int | None = Field(default=None, ge=0, le=2000)


class SommelierGenerateResult(BaseModel):
    """Wrapper enforcing an array of recipes (top-level list isn't a JSON
    Schema object — wrapping with a `recipes` key keeps responseSchema
    modes happy on every provider)."""

    recipes: list[GeneratedRecipe] = Field(min_length=1, max_length=5)


RESPONSE_MODELS: dict[str, type[BaseModel]] = {
    "beans_autofill": BeanAutofillResult,
    "syrups_autofill": AdditiveAutofillResult,
    "toppings_autofill": AdditiveAutofillResult,
    "sommelier_intro": SommelierGenerateResult,
}


def _schema_for(slot: str) -> dict | None:
    """Return the JSON-Schema dict for a slot, or None if no model is defined."""
    model = RESPONSE_MODELS.get(slot)
    return model.model_json_schema() if model else None


def _assemble_prompt(slot: str, user_template: str, fmt_vars: dict) -> str:
    """Combine the user-editable intent with the auto-appended schema block.

    Format substitution applies only to the user template; the schema block is
    a literal so users editing the template can't accidentally break the
    response contract.
    """
    try:
        intent = user_template.format(**fmt_vars)
    except (KeyError, IndexError):
        # Template uses placeholders not in fmt_vars (or vice versa). Don't
        # silently drop user content — send the template literally so they
        # can spot the problem from the LLM's reply.
        intent = user_template

    schema = _schema_for(slot)
    if schema is None:
        return intent

    import json as _json  # noqa: PLC0415
    schema_text = _json.dumps(schema, indent=2, ensure_ascii=False)
    return (
        f"{intent}\n\n"
        "--- RESPONSE FORMAT (DO NOT CHANGE) ---\n"
        "Reply with ONLY a JSON object that matches this JSON Schema. "
        "No prose, no markdown fences, no commentary.\n\n"
        f"{schema_text}"
    )


def _parse_llm_json(raw: str) -> dict | None:
    """Best-effort parse of an LLM speech reply as JSON.

    Strips markdown fences and falls back to extracting the first {...} block
    if the model wrapped its response in prose despite our instructions.
    """
    text = (raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:].lstrip()
    import json as _json  # noqa: PLC0415
    try:
        data = _json.loads(text)
    except _json.JSONDecodeError:
        import re  # noqa: PLC0415
        match = re.search(r"\{[\s\S]*\}", text)
        if match:
            try:
                data = _json.loads(match.group(0))
            except _json.JSONDecodeError:
                return None
        else:
            return None
    return data if isinstance(data, dict) else None


def _validate_parsed(slot: str, data: dict) -> tuple[dict | None, list | None]:
    """Validate parsed data against the slot's pydantic model.

    Returns (validated_dict, None) on success, (None, errors) on failure.
    Slots without a registered model accept whatever was parsed.
    """
    if slot not in RESPONSE_MODELS:
        return data, None
    try:
        validated = RESPONSE_MODELS[slot].model_validate(data)
        return validated.model_dump(), None
    except ValidationError as exc:
        # Trim error payload to schema-level info so it fits in a follow-up
        # prompt without dumping every Pydantic detail.
        return None, [
            {"loc": ".".join(str(p) for p in e["loc"]), "msg": e["msg"]}
            for e in exc.errors()
        ]


def _try_smartchain_structured():
    """Return SmartChain's structured-output helper if shipped, else None.

    SmartChain (`dzerik/ha-smartchain`) is the user's own multi-provider
    Conversation integration. When it ships an `async_generate_structured`
    helper we route LLM calls through it so that providers with native JSON
    Schema mode (OpenAI, Gemini, Anthropic tool-use, Ollama 0.5+) get a
    strict guarantee instead of best-effort prose parsing.
    """
    try:
        from custom_components.smartchain import async_generate_structured  # type: ignore  # noqa: PLC0415
        return async_generate_structured
    except ImportError:
        return None


@websocket_api.websocket_command({vol.Required("type"): "melitta_barista/prompts/list"})
@websocket_api.require_admin
@websocket_api.async_response
async def _ws_prompts_list(hass, connection, msg):
    """Return every prompt slot with its default, current override, and schema."""
    db = await _async_get_db(hass)
    cursor = await db._db.execute("SELECT slot, template FROM panel_prompts")
    overrides = {row[0]: row[1] for row in await cursor.fetchall()}
    items = []
    for slot, default in DEFAULT_PROMPTS.items():
        items.append({
            "slot": slot,
            "default": default,
            "template": overrides.get(slot, default),
            "is_default": slot not in overrides,
            # Schema is auto-appended on send; expose it read-only so users
            # can see the contract their template is paired with.
            "schema": _schema_for(slot),
            "placeholders": PROMPT_PLACEHOLDERS.get(slot, []),
        })
    _send_versioned(connection, msg["id"], {"prompts": items})


@websocket_api.websocket_command({
    vol.Required("type"): "melitta_barista/prompts/save",
    vol.Required("slot"): str,
    vol.Required("template"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def _ws_prompts_save(hass, connection, msg):
    """Persist a user override for a prompt slot (rejects unknown slot ids)."""
    if msg["slot"] not in DEFAULT_PROMPTS:
        connection.send_error(msg["id"], "unknown_slot", f"Unknown prompt {msg['slot']}")
        return
    db = await _async_get_db(hass)
    async with _write_lock(db):
        await db._db.execute(
            """INSERT INTO panel_prompts (slot, template, updated_at) VALUES (?, ?, ?)
               ON CONFLICT(slot) DO UPDATE SET template = excluded.template,
                                               updated_at = excluded.updated_at""",
            (msg["slot"], msg["template"], _now_iso()),
        )
        await db._db.commit()
    _send_versioned(connection, msg["id"], {"saved": True})


@websocket_api.websocket_command({
    vol.Required("type"): "melitta_barista/prompts/preview",
    vol.Required("slot"): str,
    vol.Optional("entry_id"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def _ws_prompts_preview(hass, connection, msg):
    """Return the exact prompt text that would be sent for a given slot.

    The text-mode result is what callers see when no SmartChain agent is
    selected: the user template (with sample fmt_vars) + the auto-appended
    JSON Schema block. For sommelier_intro we additionally inline the
    dynamic context block built from current DB / HA state so the user can
    inspect the full message that the next /generate call will produce.
    """
    slot = msg["slot"]
    if slot not in DEFAULT_PROMPTS:
        connection.send_error(msg["id"], "unknown_slot", slot)
        return

    if slot == "beans_autofill":
        sample = {
            "brand": "Lavazza",
            "product": "Crema e Aroma",
            "website_hint": (
                "\n\nProducer page URL: https://www.lavazza.com/.../crema-e-aroma. "
                "If you have the ability to browse the web, prefer the page "
                "content over your training data; otherwise use it as a hint of "
                "what kind of product this is."
            ),
        }
        template = await _resolve_prompt(hass, slot)
        prompt = _assemble_prompt(slot, template, sample)
        _send_versioned(connection, msg["id"], {"prompt": prompt, "sample": sample})
        return

    if slot == "sommelier_intro":
        from .ai_recipes import _build_prompt  # noqa: PLC0415
        try:
            db = await _async_get_db(hass)
            hoppers = await db.async_get_hoppers()
            milk_types = await db.async_get_milk()
            extras = await db.async_get_pantry_extras()
        except Exception:  # noqa: BLE001
            hoppers = {"hopper1": None, "hopper2": None}
            milk_types = []
            extras = {}
        intro = await _resolve_prompt(hass, slot)
        # When entry_id is provided, hydrate caps (cache → derive → None) so
        # the preview matches what /sommelier/generate would actually produce.
        caps = None
        target_entry_id = msg.get("entry_id")
        if target_entry_id is not None:
            cap_db = hass.data.get(DOMAIN, {}).get("sommelier_db")
            if cap_db is not None:
                row = await cap_db.async_get_capabilities(target_entry_id)
                if row is not None:
                    try:
                        from .capabilities import LiveCapabilities  # noqa: PLC0415
                        caps = LiveCapabilities.from_json(row["json_payload"])
                    except Exception:  # noqa: BLE001 — corrupt cache, fall through
                        caps = None
            if caps is None:
                entry = hass.config_entries.async_get_entry(target_entry_id)
                if entry is not None and getattr(entry, "runtime_data", None) is not None:
                    try:
                        from .capabilities import derive_capabilities  # noqa: PLC0415
                        caps = derive_capabilities(entry.runtime_data)
                    except ValueError:
                        caps = None
        # Anti-repeat context, mirroring ws_generate so the preview shows
        # the full message the next /generate call will produce. The
        # preview has no machine_profile in its request, so the summaries
        # are unscoped (all favorites + recent history). Best-effort.
        existing_recipes = None
        try:
            from .ai_recipes import _existing_recipe_summaries  # noqa: PLC0415
            db = await _async_get_db(hass)
            existing_recipes = await _existing_recipe_summaries(
                db, machine_profile=None
            )
        except Exception:  # noqa: BLE001
            existing_recipes = None
        # Honor the compact-prompt setting so the preview shows exactly
        # what the next /generate call will send. Best-effort: default full.
        compact = False
        try:
            _settings_db = await _async_get_db(hass)
            compact = _resolve_compact_prompt(await _settings_db.async_get_settings())
        except Exception:  # noqa: BLE001
            compact = False
        prebuilt = _build_prompt(
            hopper1_bean=(hoppers.get("hopper1") or {}).get("bean"),
            hopper2_bean=(hoppers.get("hopper2") or {}).get("bean"),
            milk_types=milk_types,
            mode="surprise_me",
            preference=None,
            count=3,
            extras=extras or None,
            intro=intro,
            omit_output_format=True,
            caps=caps,
            existing_recipes=existing_recipes,
            compact=compact,
        )
        schema = _schema_for(slot)
        if schema is not None:
            import json as _json  # noqa: PLC0415
            prebuilt += (
                "\n\n--- RESPONSE FORMAT (DO NOT CHANGE) ---\n"
                "Reply with ONLY a JSON object that matches this JSON Schema. "
                "No prose, no markdown fences, no commentary.\n\n"
                f"{_json.dumps(schema, indent=2, ensure_ascii=False)}"
            )
        _send_versioned(connection, msg["id"], {
            "prompt": prebuilt,
            "sample": {"count": 3, "mode": "surprise_me"},
        })
        return

    # Slots without a custom preview path: just substitute placeholder
    # values from PROMPT_PLACEHOLDERS and run the generic assembler.
    template = await _resolve_prompt(hass, slot)
    sample = {ph["name"]: f"<{ph['name']}>" for ph in PROMPT_PLACEHOLDERS.get(slot, [])}
    prompt = _assemble_prompt(slot, template, sample)
    _send_versioned(connection, msg["id"], {"prompt": prompt, "sample": sample})


@websocket_api.websocket_command({
    vol.Required("type"): "melitta_barista/prompts/reset",
    vol.Required("slot"): str,
})
@websocket_api.require_admin
@websocket_api.async_response
async def _ws_prompts_reset(hass, connection, msg):
    """Drop a slot override so the bundled default takes over again."""
    db = await _async_get_db(hass)
    async with _write_lock(db):
        await db._db.execute("DELETE FROM panel_prompts WHERE slot = ?", (msg["slot"],))
        await db._db.commit()
    _send_versioned(connection, msg["id"], {"reset": True})


async def _resolve_prompt(hass, slot: str) -> str:
    """Return the user override for a prompt slot, or the bundled default."""
    default = DEFAULT_PROMPTS.get(slot, "")
    try:
        db = await _async_get_db(hass)
        cursor = await db._db.execute(
            "SELECT template FROM panel_prompts WHERE slot = ?", (slot,)
        )
        row = await cursor.fetchone()
        if row:
            return row[0]
    except Exception:  # noqa: BLE001
        pass
    return default


# llm agents --------------------------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): "melitta_barista/llm/agents"})
@websocket_api.async_response
async def _ws_llm_agents(hass, connection, msg):
    """List available HA conversation agents.

    Modern HA (2024.6+) exposes each agent as an entity in the
    `conversation` domain. We enumerate them from the state machine — the
    most stable cross-version interface — and prepend the legacy/default
    "Home Assistant" agent so users can fall back to it without picking a
    specific entity.
    """
    agents: list[dict[str, str]] = [
        {"id": "homeassistant", "name": "Home Assistant (default)"},
    ]
    for state in hass.states.async_all("conversation"):
        agents.append({
            "id": state.entity_id,
            "name": state.attributes.get("friendly_name") or state.entity_id,
        })
    _send_versioned(connection, msg["id"], {"agents": agents})


# ── api/info — discovery handshake ──────────────────────────────────────


@websocket_api.websocket_command({vol.Required("type"): "melitta_barista/api/info"})
@websocket_api.async_response
async def _ws_api_info(hass: HomeAssistant, connection, msg) -> None:
    """Return the WS API contract version and a snapshot of available types.

    Discovery endpoint for external consumers (mobile app, Lovelace
    cards, REST gateways). Not gated behind require_admin so any
    authenticated WS session can probe the surface. See
    docs/SOMMELIER_API.md for the canonical per-endpoint contract.
    """
    from homeassistant.loader import async_get_integration  # noqa: PLC0415
    from .sommelier_db import SCHEMA_VERSION  # noqa: PLC0415

    try:
        integration = await async_get_integration(hass, DOMAIN)
        integration_version = integration.manifest.get("version", "unknown")
    except Exception:  # noqa: BLE001
        integration_version = "unknown"

    # Snapshot of registered WS commands. Filtered to our domain prefix so
    # consumers see exactly the integration's surface, not HA's globals.
    # `hass.data["websocket_api"]` is the framework's command registry —
    # falling back to an empty dict keeps the handshake safe in tests.
    registry = hass.data.get("websocket_api", {}) or {}
    endpoints = sorted(
        cmd for cmd in registry
        if isinstance(cmd, str) and cmd.startswith(f"{DOMAIN}/")
    )

    _send_versioned(
        connection,
        msg["id"],
        {
            "api_version": API_VERSION,
            "integration_version": integration_version,
            "schema_db_version": SCHEMA_VERSION,
            "endpoints": endpoints,
        },
    )


# ── registration ────────────────────────────────────────────────────────


_STATUS_SCHEMA = vol.Schema({
    vol.Required("type"): "melitta_barista/status",
    vol.Required("entry_id"): str,
})

_DIAG_SCHEMA = vol.Schema({
    vol.Required("type"): "melitta_barista/diagnostics",
    vol.Required("entry_id"): str,
})

_DIAG_CLEAR_SCHEMA = vol.Schema({
    vol.Required("type"): "melitta_barista/diagnostics/clear",
    vol.Required("entry_id"): str,
})

_RECIPES_LIST_SCHEMA = vol.Schema({
    vol.Required("type"): "melitta_barista/recipes/list",
    vol.Required("entry_id"): str,
})

_DIAG_LLM_CALLS_SCHEMA = vol.Schema({
    vol.Required("type"): "melitta_barista/diagnostics/llm_calls",
})

_UI_CONTRACT_SCHEMA = vol.Schema({
    vol.Required("type"): "melitta_barista/ui_contract/get",
    vol.Required("entry_id"): str,
})

_VOCAB_GET_SCHEMA = vol.Schema({
    vol.Required("type"): "melitta_barista/vocab/get",
})


def _wrap_sync_with_schema(handler, schema, *, admin: bool = False):
    """Wrap a sync `(hass, connection, msg)` handler with a vol schema decorator.

    When admin is True, an admin-only check is layered between the schema
    decorator and the handler so unauthenticated/non-admin callers get
    `unauthorized` without the handler being invoked.
    """
    cmd = websocket_api.require_admin(handler) if admin else handler
    return websocket_api.websocket_command(schema.schema)(cmd)


@callback
def async_register_panel_websocket(hass: HomeAssistant) -> None:
    """Register all panel WS commands. Idempotent via hass.data flag."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("panel_api_registered"):
        return

    debug_ws.register_commands(hass)
    async_register_command(hass, ws_status_profile)
    async_register_command(hass, _ws_api_info)
    async_register_command(hass, _wrap_sync_with_schema(_ws_status, _STATUS_SCHEMA))
    async_register_command(
        hass, _wrap_sync_with_schema(_ws_diagnostics, _DIAG_SCHEMA, admin=True)
    )
    async_register_command(
        hass,
        _wrap_sync_with_schema(_ws_diagnostics_clear, _DIAG_CLEAR_SCHEMA, admin=True),
    )
    async_register_command(
        hass,
        _wrap_sync_with_schema(
            _ws_diagnostics_llm_calls, _DIAG_LLM_CALLS_SCHEMA, admin=True
        ),
    )
    async_register_command(
        hass, _wrap_sync_with_schema(_ws_recipes_list, _RECIPES_LIST_SCHEMA)
    )
    async_register_command(
        hass,
        _wrap_sync_with_schema(_ws_ui_contract, _UI_CONTRACT_SCHEMA, admin=False),
    )
    # machine-domain i18n (UI Contract v2 §6.3) — admin=False, async
    # (executor file I/O on first use per locale)
    async_register_command(hass, _ws_i18n_get)
    # sommelier enum vocabulary (UI Contract v3 §9.2) — admin=False is
    # deliberate (machine-independent constant-data lane, see handler)
    async_register_command(
        hass,
        _wrap_sync_with_schema(_ws_vocab_get, _VOCAB_GET_SCHEMA, admin=False),
    )

    # producers
    async_register_command(hass, _ws_producers_list)
    async_register_command(hass, _ws_producers_add)
    async_register_command(hass, _ws_producers_update)
    async_register_command(hass, _ws_producers_delete)

    # beans LLM autofill
    async_register_command(hass, _ws_beans_autofill)
    # syrups + toppings LLM autofill (mirror of /beans/autofill for P8b)
    async_register_command(hass, _ws_syrups_autofill)
    async_register_command(hass, _ws_toppings_autofill)

    # additives — syrups + toppings (milk lives in sommelier_api.py)
    for handler in (*_SYRUPS_HANDLERS, *_TOPPINGS_HANDLERS):
        async_register_command(hass, handler)
    async_register_command(hass, _SYRUPS_UPDATE)
    async_register_command(hass, _TOPPINGS_UPDATE)
    async_register_command(hass, _SYRUPS_SET_AVAILABLE)
    async_register_command(hass, _TOPPINGS_SET_AVAILABLE)

    # tags + prompts + LLM agent picker
    async_register_command(hass, _ws_tags_list)
    async_register_command(hass, _ws_tags_add)
    async_register_command(hass, _ws_tags_delete)
    async_register_command(hass, _ws_prompts_list)
    async_register_command(hass, _ws_prompts_save)
    async_register_command(hass, _ws_prompts_reset)
    async_register_command(hass, _ws_prompts_preview)
    async_register_command(hass, _ws_llm_agents)

    domain_data["panel_api_registered"] = True
    _LOGGER.debug("Panel WS API registered")
