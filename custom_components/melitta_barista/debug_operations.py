"""Entry-scoped debugger catalog and confirmed operations on the existing BLE client."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from secrets import token_urlsafe
from time import monotonic
from typing import Any

from bleak.exc import BleakError

from .ble_client import MelittaBleClient
from .const import CMD_READ_NUMERICAL, CMD_WRITE_NUMERICAL
from .debug_registers import Register, registers
from .protocol import encode_numerical_request
from .protocol_catalog import CATALOG

_MAX_CONFIRMATIONS = 32
_CONFIRMATION_SECONDS = 60


def connection_identity(client: MelittaBleClient) -> tuple:
    """Identify the live link, model and firmware without exposing them to a client."""
    link = client._client
    return (
        id(link),
        link,
        client.connected,
        client.brand.brand_slug,
        client.capabilities,
        client.machine_type,
        client.firmware_version,
        client.model_name,
    )


def require_ready(client: MelittaBleClient, *, owns_brew_lock: bool = False) -> None:
    """Allow manual traffic only with a ready status from the current connection."""
    if not client.connected:
        raise ValueError("disconnected")
    if (
        client._status_connection is not client._client
        or client._protocol.awaiting_action_status
        or not client._protocol.has_recent_status(client._poll_interval + client._frame_timeout)
        or not client.status
        or not client.status.is_ready
        or (not owns_brew_lock and client._brew_lock.locked())
    ):
        raise ValueError("busy")


@dataclass(frozen=True)
class _Confirmation:
    user: str
    field: str
    value: int
    expires: float


class DebugOperations:
    """Own the known values and single-use confirmations of one entry generation."""

    def __init__(
        self, client: MelittaBleClient, entry_id: str, is_current: Callable[[], bool]
    ):
        self.client = client
        self.entry_id = entry_id
        self._is_current = is_current
        self._identity = connection_identity(client)
        rows = registers(client.brand, client.capabilities, client.firmware_version, client.machine_type)
        self._fields = {row.field: row for row in rows}
        self._known: dict[str, int] = {}
        self._confirmations: dict[str, _Confirmation] = {}
        self._closed = False

    def close(self) -> None:
        """Invalidate queued requests and discard the session's values and approvals."""
        self._closed = True
        self._confirmations.clear()
        self._known.clear()

    def invalidate_setting(self, field: str) -> None:
        """Discard approvals and previous values after a write from any debugger session."""
        self._confirmations = {
            k: v for k, v in self._confirmations.items() if v.field != field
        }
        self._known.pop(field, None)

    def _check_current(self) -> None:
        if (
            self._closed
            or not self._is_current()
            or connection_identity(self.client) != self._identity
        ):
            raise ValueError("stale_session")

    def _guard(self, *, owns_brew_lock: bool = False) -> bool:
        self._check_current()
        require_ready(self.client, owns_brew_lock=owns_brew_lock)
        return True

    def catalog(self) -> dict:
        """Describe the operations and value domains for this model without BLE traffic."""
        self._check_current()
        return {
            "fields": [row.describe() for row in self._fields.values()],
            "commands": {
                name: {"payload_size": row.tx, "request": list(row.request)}
                for name, row in CATALOG.commands.items() if row.request is not None
            },
        }

    def _resolve(self, operation: str, field: str, value: int | None) -> Register:
        self._guard()
        row = self._fields.get(field)
        if row is None:
            raise ValueError("unsupported_field")
        if operation == row.read:
            if value is not None:
                raise ValueError("invalid_value")
            return row
        if operation != "write_setting" or not row.writable:
            raise ValueError("unsupported_operation")
        if type(value) is not int or (row.options and value not in dict(row.options)):
            raise ValueError("invalid_value")
        if row.minimum is not None and not row.minimum <= value <= row.maximum:
            raise ValueError("invalid_value")
        self.client.brand.validate_setting(
            self.client.capabilities, row.register, value
        )
        return row

    def preview(
        self, user_id: str, operation: str, field: str, value: int | None = None
    ) -> dict:
        """Preview the typed payload and issue a short-lived approval for a setting write."""
        row = self._resolve(operation, field, value)
        result: dict[str, Any] = {
            "operation": operation,
            "field": field,
            "command": CMD_READ_NUMERICAL if value is None else CMD_WRITE_NUMERICAL,
            "encoded_hex": encode_numerical_request(row.register, value).hex(),
            "value": value,
            "old_value": self._known.get(field),
        }
        if value is not None:
            now = monotonic()
            self._confirmations = {
                k: v for k, v in self._confirmations.items() if v.expires > now
            }
            if len(self._confirmations) >= _MAX_CONFIRMATIONS:
                self._confirmations.pop(next(iter(self._confirmations)))
            token = token_urlsafe(24)
            self._confirmations[token] = _Confirmation(
                user_id, field, value, now + _CONFIRMATION_SECONDS
            )
            result["confirmation"] = token
        return result

    async def read(self, field: str) -> dict:
        """Read a catalog field once and preserve the original numeric response."""
        self._guard()
        row = self._fields.get(field)
        if row is None:
            raise ValueError("unsupported_field")
        reader = (
            self.client.read_statistic
            if row.read == "read_statistic"
            else self.client.read_setting
        )
        try:
            raw = await reader(row.register, send_guard=self._guard)
        except (BleakError, OSError):
            raw = None
        self._check_current()
        if raw is None:
            return {"status": "no_response", "raw": None, "value": None}
        self._known[field] = raw
        return {"status": "read", "raw": raw, "value": row.interpret(raw)}

    async def execute(
        self,
        user_id: str,
        operation: str,
        field: str,
        value: int | None = None,
        confirmation: str | None = None,
    ) -> dict:
        """Execute a typed read or submit one confirmed write with optional read-back."""
        row = self._resolve(operation, field, value)
        if operation == row.read:
            if confirmation is not None:
                raise ValueError("invalid_confirmation")
            return await self.read(field)
        approval = self._confirmations.get(confirmation)
        if (
            approval is None
            or approval.user != user_id
            or approval.field != field
            or approval.value != value
            or approval.expires <= monotonic()
        ):
            raise ValueError("invalid_confirmation")
        # Other previews for this setting refer to the same previous device state.
        self.invalidate_setting(field)

        def eligible() -> bool:
            if approval.expires <= monotonic():
                raise ValueError("invalid_confirmation")
            return self._guard(owns_brew_lock=True)

        try:
            acknowledged = await self.client.write_setting(
                row.register,
                approval.value,
                send_guard=eligible,
            )
        except (BleakError, OSError):
            return {"status": "unknown_outcome", "read_back": None}
        if not acknowledged:
            return {"status": "rejected", "read_back": None}
        try:
            read_back = (await self.read(field))["raw"]
        except ValueError:
            # The acknowledgement still stands if the machine became busy or disconnected.
            read_back = None
        return {
            "status": "verified" if read_back == value else "acknowledged",
            "read_back": read_back,
        }
