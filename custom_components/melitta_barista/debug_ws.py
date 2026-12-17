"""Admin-only diagnostic WebSocket commands for one configured machine."""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback

from .const import CONF_BLE_DEBUGGER, DOMAIN
from .debug_operations import DebugOperations, connection_identity
from .debug_snapshots import capture_snapshot
from .debug_trace import (
    MAX_FRAME,
    MAX_IMPORT,
    MAX_ROWS,
    TraceBuffer,
    decode_hex,
    decoder_catalog,
    import_trace,
)

_PREFIX = f"{DOMAIN}/debug/"
_ENTRY_STATES = "ble_debug_sessions"
_FIELD = vol.All(str, vol.Length(min=1, max=64))
_TOKEN = vol.All(str, vol.Length(min=1, max=128))
_OPERATION = {
    vol.Required("operation"): vol.In(
        ("read_statistic", "read_setting", "write_setting")
    ),
    vol.Required("field"): _FIELD,
    vol.Optional("value"): int,
}
_COMMANDS = {
    "open": {},
    "close": {},
    "catalog": {},
    "preview": _OPERATION,
    "execute": {**_OPERATION, vol.Optional("confirmation"): _TOKEN},
    "trace": {},
    "export": {vol.Required("ids"): vol.All(list, vol.Length(max=MAX_ROWS), [int])},
    "decode": {
        vol.Required("profile"): vol.In(("melitta", "nivona")),
        vol.Required("layer"): vol.In(("application", "transport")),
        vol.Required("hex"): vol.All(str, vol.Length(max=MAX_FRAME * 4)),
        vol.Optional("direction"): vol.In(("rx", "tx")),
        vol.Optional("variant"): _FIELD,
    },
    "import": {vol.Required("text"): vol.All(str, vol.Length(max=MAX_IMPORT))},
    "snapshot": {
        vol.Required("fields"): vol.All(list, vol.Length(min=1, max=32), [_FIELD])
    },
}


def available(entry: ConfigEntry) -> bool:
    """Return whether an administrator can open a debugger for the loaded entry."""
    return (
        entry.state is ConfigEntryState.LOADED
        and entry.options.get(CONF_BLE_DEBUGGER) is True
        and getattr(entry, "runtime_data", None) is not None
    )


@dataclass
class _Session:
    connection: websocket_api.ActiveConnection
    user_id: str
    subscription: int
    identity: tuple
    ops: DebugOperations


@dataclass
class _EntryState:
    client: Any
    sessions: dict[str, _Session] = field(default_factory=dict)
    trace: TraceBuffer | None = None
    busy: bool = False
    comparison_id: str = field(default_factory=lambda: secrets.token_hex(12))
    comparison_model: tuple | None = None

    def close(self, token: str, *, unsubscribe: bool = True) -> None:
        session = self.sessions.pop(token, None)
        if session is None:
            return
        session.ops.close()
        if unsubscribe:
            session.connection.subscriptions.pop(session.subscription, None)
        if not self.sessions and self.trace is not None:
            self.client.set_debug_trace(None)
            self.trace.clear()
            self.trace = None


@callback
def clear_entry(hass: HomeAssistant, entry_id: str, *, unload: bool = False) -> None:
    """Invalidate sessions and release their capture when an entry changes."""
    states = hass.data.get(DOMAIN, {}).get(_ENTRY_STATES, {})
    if state := states.get(entry_id):
        for token in list(state.sessions):
            state.close(token)
        if unload or not state.busy:
            states.pop(entry_id)


def _open(entry, state, connection, msg):
    identity = connection_identity(state.client)
    model = (state.client.brand.brand_slug, state.client.model_name, state.client.firmware_version)
    if state.comparison_model != model:
        state.comparison_id = secrets.token_hex(12)
        state.comparison_model = model
    for existing, session in list(state.sessions.items()):
        if session.identity != identity:
            state.close(existing)
    if len(state.sessions) >= 16:
        raise ValueError("too_many_sessions")
    token = secrets.token_urlsafe(24)
    user_id = connection.user.id

    def current() -> bool:
        return (
            token in state.sessions
            and connection.user.is_admin
            and connection.user.id == user_id
            and available(entry)
            and entry.runtime_data is state.client
            and connection_identity(state.client) == identity
        )

    ops = DebugOperations(state.client, entry.entry_id, current)
    if state.trace is None:
        state.trace = TraceBuffer()
        state.client.set_debug_trace(state.trace)
    state.sessions[token] = _Session(connection, user_id, msg["id"], identity, ops)
    # HA iterates the subscriptions dictionary on socket close and clears it
    # after invoking all callbacks. An explicit close removes its own callback.
    connection.subscriptions[msg["id"]] = lambda: state.close(token, unsubscribe=False)
    return {"session_id": token, "comparison_id": state.comparison_id}


async def _dispatch(hass, connection, msg):
    action = msg["type"].removeprefix(_PREFIX)
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    if entry is None or entry.domain != DOMAIN:
        raise ValueError("entry_not_found")
    if entry.options.get(CONF_BLE_DEBUGGER) is not True:
        clear_entry(hass, entry.entry_id)
        raise ValueError("debugger_disabled")
    if not available(entry):
        raise ValueError("entry_unavailable")

    states = hass.data.setdefault(DOMAIN, {}).setdefault(_ENTRY_STATES, {})
    state = states.get(entry.entry_id)
    if state is not None and state.client is not entry.runtime_data:
        clear_entry(hass, entry.entry_id, unload=True)
        state = None
    if action == "open":
        if state is None:
            states[entry.entry_id] = state = _EntryState(entry.runtime_data)
        return _open(entry, state, connection, msg)
    token = msg["session_id"]
    session = state.sessions.get(token) if state else None
    if (
        session is None
        or session.connection is not connection
        or session.user_id != connection.user.id
    ):
        raise ValueError("invalid_session")
    if action == "close":
        state.close(token)
        return {}
    if connection_identity(state.client) != session.identity:
        state.close(token)
        raise ValueError("invalid_session")

    if action == "catalog":
        return {
            **session.ops.catalog(),
            **decoder_catalog(state.client.brand.brand_slug, state.client.capabilities),
        }
    if action == "trace":
        return state.trace.snapshot()
    if action == "export":
        return state.trace.export(msg["ids"])
    if action == "decode":
        client = state.client
        active = decoder_catalog(client.brand.brand_slug, client.capabilities)
        same_model = (
            msg["profile"] == active["profile"] and active["variant"] is not None
            and msg.get("variant") == active["variant"]
        )
        return decode_hex(
            msg["profile"],
            msg["layer"],
            msg["hex"],
            direction=msg.get("direction"),
            variant=msg.get("variant"),
            firmware=client.firmware_version if same_model else None,
        )
    if action == "import":
        return import_trace(msg["text"])
    if action == "preview":
        if state.busy and msg["operation"] == "write_setting":
            raise ValueError("busy")
        return session.ops.preview(
            session.user_id, msg["operation"], msg["field"], msg.get("value")
        )

    # Refuse overlapping manual requests for this entry, including ones from
    # another administrator. Do not enqueue an operation for a later machine state.
    if state.busy:
        raise ValueError("busy")
    state.busy = True

    def guard() -> None:
        if (
            token not in state.sessions
            or entry.runtime_data is not state.client
            or not available(entry)
            or not connection.user.is_admin
            or connection.user.id != session.user_id
        ):
            raise ValueError("invalid_session")

    try:
        if action == "snapshot":
            result = await capture_snapshot(
                hass,
                state.client,
                msg["fields"],
                operations=session.ops,
                guard=guard,
            )
            result["comparison_id"] = state.comparison_id
        elif action == "execute":
            result = await session.ops.execute(
                session.user_id,
                msg["operation"],
                msg["field"],
                msg.get("value"),
                msg.get("confirmation"),
            )
            if msg["operation"] == "write_setting":
                for other in state.sessions.values():
                    if other is not session:
                        other.ops.invalidate_setting(msg["field"])
        else:
            raise ValueError("unsupported_operation")
        guard()
        return result
    finally:
        state.busy = False


@websocket_api.require_admin
@websocket_api.async_response
async def _handle(hass, connection, msg) -> None:
    try:
        result = await _dispatch(hass, connection, msg)
    except ValueError as err:
        reason = str(err)
        code = reason if reason.isidentifier() else "invalid_input"
        connection.send_error(msg["id"], code, reason)
    else:
        connection.send_result(msg["id"], {"schema_version": 1, **result})


@callback
def register_commands(hass: HomeAssistant) -> None:
    """Register a closed schema and an administrator check for every action."""
    for action, fields in _COMMANDS.items():
        name = f"{_PREFIX}{action}"
        schema = {
            vol.Required("type"): name,
            vol.Required("entry_id"): _TOKEN,
            **fields,
        }
        if action != "open":
            schema[vol.Required("session_id")] = _TOKEN
        websocket_api.async_register_command(
            hass,
            name,
            _handle,
            websocket_api.BASE_COMMAND_MESSAGE_SCHEMA.extend(schema),
        )
