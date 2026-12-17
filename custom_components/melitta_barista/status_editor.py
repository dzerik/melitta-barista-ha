"""Per-entry display profiles and offline comparison for the diagnostics panel."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from hashlib import sha256
import json
import logging
from pathlib import Path
import re
import struct
from uuid import uuid4

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .brands.nivona import status_model_number
from .brands.nivona._catalog import (
    FAMILY_STATUS_PROFILES, MAX_TEXT, MODEL_FAMILIES, MODEL_STATUS, OBSERVERS,
    PROFILES, SCHEMA, ProfileError, parse_draft,
)
from .brands.nivona._replay import MAX_FRAMES, compare, samples
from .brands.nivona._status import parse_status
from .const import DOMAIN

_LOGGER = logging.getLogger("melitta_barista")
_UNKNOWN = "unknown"


def profile_store(hass: HomeAssistant, entry_id: str) -> Store:
    """Keep local edits outside the integration installation."""
    return Store(hass, 1, f"{DOMAIN}.status_profile.{entry_id}", atomic_writes=True)


def _model(client) -> str:
    dis = client.dis_info or {}
    candidates = (
        client.serial_number, dis.get("serial"), getattr(client._ble_device, "name", None), client._device_name,
    )
    return status_model_number(dis, candidates) or _UNKNOWN


def _fingerprint(profile):
    return sha256(profile.to_yaml().encode()).hexdigest()


_STOCK_HASHES = {key: _fingerprint(profile) for key, profile in PROFILES.items()}


def display_status(client, status=None):
    """Return a display-only decoding. All control paths keep the native status."""
    if status is None:
        status = client.status
    editor = getattr(client, "status_editor", None)
    if isinstance(editor, StatusEditor):
        return editor.display(status)
    return status


class StatusEditor:
    """One local overlay per entry, independent of BLE dispatch and control state."""

    def __init__(self, hass, entry, client):
        self.hass = hass
        self.entry = entry
        self.client = client
        self.store = profile_store(hass, entry.entry_id)
        self.listeners: set[Callable] = set()
        self.lock = asyncio.Lock()
        self.revision = uuid4().hex
        self.saved = None
        self.draft = None

    async def load(self) -> None:
        """Restore a valid override. Stale overrides stay dormant until reviewed."""
        self.saved = await self.store.async_load()
        if self.saved is None:
            return
        try:
            if not isinstance(self.saved, dict) or self.saved["profile"] not in PROFILES:
                raise ValueError("Invalid binding")
            self.draft = await self.hass.async_add_executor_job(
                parse_draft, self.saved["yaml"], self.saved["profile"],
            )
        except (ValueError, KeyError, TypeError):
            _LOGGER.warning("Invalid stored status profile. Using built-in decoding")
            self.saved = {}

    def _identity(self):
        client = self.client
        model = _model(client)
        key = getattr(client.status, "status_profile_key", None)
        if not key:
            key = getattr(client.capabilities, "status_profile_key", None)
        if not key:
            # A known advertisement can identify a profile before the first HX.
            key = OBSERVERS.get(model) or MODEL_STATUS.get(model) or FAMILY_STATUS_PROFILES.get(
                MODEL_FAMILIES.get(model, "")
            )
        if not key and self.saved:
            key = self.saved.get("profile")
        return key or _UNKNOWN, model

    def _active(self, key, model):
        return (
            self.draft is not None and key == self.draft.name
            and self.saved.get("model") == model and self.saved.get("base") == _STOCK_HASHES.get(key)
        )

    def display(self, status):
        """Reinterpret a complete HX frame for the display consumers only."""
        if status is None or self.draft is None or not self._active(status.status_profile_key, _model(self.client)):
            return status
        values = (status.raw_process, status.raw_sub_process, status.raw_message, status.raw_progress)
        if None in values:
            return status
        result = parse_status(
            getattr(self.client.capabilities, "family_key", None), struct.pack(">hhhh", *values),
            status_profile_key=self.draft.name, draft=self.draft,
        )
        result.brew_blocked = True
        result.prompt_confirmable = False
        return result

    def _snapshot(self, key, model):
        stock = PROFILES[key].to_yaml()
        firmware = self.client.firmware_version or ""
        return {
            "profile": key, "model": model,
            "firmware": firmware if re.fullmatch(r"[0-9]{4}[A-Z]\d{3}[A-Z]\d{2}", firmware) else "",
            "stock": stock,
            "yaml": self.saved.get("yaml", stock) if self.saved else stock,
            "active": self._active(key, model),
            "saved": self.saved is not None,
            "revision": self.revision,
            "schema": SCHEMA,
        }

    async def handle(self, msg):
        """Validate, compare or atomically replace a display profile for the selected machine."""
        async with self.lock:
            key, model = self._identity()
            if key not in PROFILES:
                raise ValueError("profile_unavailable")
            action = msg["action"]
            if action == "read":
                return self._snapshot(key, model)
            if not self._loaded() or (
                msg.get("revision"), msg.get("profile"), msg.get("model")
            ) != (self.revision, key, model):
                raise ValueError("profile_changed")
            if action == "reset":
                await self.store.async_remove()
                self.saved = self.draft = None
            else:
                draft = await self.hass.async_add_executor_job(parse_draft, msg.get("yaml", ""), key)
                if action == "validate":
                    return {"valid": True}
                if action == "compare":
                    rows = msg.get("frames")
                    if rows is None:
                        rows = [r for r in self.client._protocol._frame_log if r["cmd"] == "HX" and r["len"] == 8]
                    family = getattr(self.client.capabilities, "family_key", None)
                    result = await self.hass.async_add_executor_job(compare, family, PROFILES[key], draft, samples(rows))
                    return {"report": result}
                if action != "apply" or not self._loaded() or self._identity() != (key, model):
                    raise ValueError("profile_changed")
                saved = {
                    "yaml": msg["yaml"], "model": model, "profile": key, "base": _STOCK_HASHES[key],
                }
                await self.store.async_save(saved)
                self.saved, self.draft = saved, draft
            self.revision = uuid4().hex
            for refresh in tuple(self.listeners):
                refresh()
            return self._snapshot(key, model)

    def _loaded(self):
        return self.entry.state == ConfigEntryState.LOADED and self.entry.runtime_data is self.client


def _preview(msg: dict) -> dict:
    """Run the editor on a recorded NIVO 8112 cycle without a client or storage."""
    model = "8112"
    key = OBSERVERS[model]
    revision = _STOCK_HASHES[key]
    stock = PROFILES[key]
    action = msg["action"]
    if action not in ("read", "validate", "compare"):
        raise ValueError("demo_read_only")
    if action == "read":
        draft = stock
    else:
        if (msg.get("revision"), msg.get("profile"), msg.get("model")) != (revision, key, model):
            raise ValueError("profile_changed")
        draft = parse_draft(msg.get("yaml", ""), key)
        if action == "validate":
            return {"valid": True}
    frames = msg.get("frames") if action == "compare" else None
    if frames is None:
        path = Path(__file__).parent / "brands" / "nivona" / "demo-8112.json"
        frames = json.loads(path.read_text(encoding="utf-8"))
    report = compare(None, stock, draft, samples(frames))
    report["demo"] = True
    if action == "compare":
        return {"report": report}
    text = stock.to_yaml()
    return {
        "demo": True, "profile": key, "model": model, "firmware": "1040G017B17",
        "stock": text, "yaml": text, "schema": SCHEMA, "revision": revision, "report": report,
    }


@websocket_api.websocket_command({
    vol.Required("type"): f"{DOMAIN}/status_profile",
    vol.Required("entry_id"): str,
    vol.Optional("demo", default=False): bool,
    vol.Required("action"): vol.In(("read", "validate", "compare", "apply", "reset")),
    vol.Optional("revision"): str,
    vol.Optional("profile"): str,
    vol.Optional("model"): str,
    vol.Optional("yaml"): vol.All(str, vol.Length(max=MAX_TEXT)),
    vol.Optional("frames"): vol.All(list, vol.Length(max=MAX_FRAMES), [{
        vol.Required("cmd"): "HX", vol.Required("ts"): vol.Any(int, float),
        vol.Required("hex"): vol.All(str, vol.Length(min=16, max=16)),
    }]),
})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_status_profile(hass, connection, msg):
    """Offer live Nivona editing or an isolated preview on a loaded Melitta entry."""
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    client = getattr(entry, "runtime_data", None)
    if client is None or entry.domain != DOMAIN or entry.state != ConfigEntryState.LOADED:
        connection.send_error(msg["id"], "profile_unavailable", "Status profile unavailable")
        return
    editor = getattr(client, "status_editor", None)
    try:
        if msg.get("demo") and client.brand.brand_slug == "melitta":
            result = await hass.async_add_executor_job(_preview, msg)
        elif not msg.get("demo") and isinstance(editor, StatusEditor) and editor._loaded():
            result = await editor.handle(msg)
        else:
            connection.send_error(msg["id"], "profile_unavailable", "Status profile unavailable")
            return
    except ProfileError as err:
        result = {"valid": False, "error": str(err), "line": err.line, "column": err.column}
    except ValueError as err:
        connection.send_error(msg["id"], "invalid_input", str(err))
        return
    connection.send_result(msg["id"], {"schema_version": 1, **result})
