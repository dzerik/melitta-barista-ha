"""An exclusive, cancellable lock-screen transfer on one machine connection."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Iterator
from typing import TYPE_CHECKING
from uuid import uuid4

from .picture_image import MAX_BYTES, MIN_BYTES, PictureError, picture_spec

if TYPE_CHECKING:
    from .ble_client import MelittaBleClient

_LOGGER = logging.getLogger("melitta_barista")
_pace = asyncio.sleep
_END = b"\xfe\xfe" + bytes(51)


def image_blocks(jpeg: bytes) -> Iterator[bytes]:
    """Yield zero-based 53-byte application blocks without the final marker."""
    for number, start in enumerate(range(0, len(jpeg), 51)):
        yield number.to_bytes(2, "big") + jpeg[start:start + 51].ljust(51, b"\x00")


class PictureTransfer:
    """Track one upload without storing photo data in diagnostics or state."""

    def __init__(self, client: MelittaBleClient) -> None:
        self.client = client
        self._task: asyncio.Task | None = None
        self._cancel = False
        self._error: str | None = None
        self._revision = 0
        self.enabled: bool | None = None
        self.new_session()

    def new_session(self) -> None:
        """Invalidate open panels whenever a new handshake succeeds."""
        self.session = uuid4().hex
        self.enabled = None
        if not self.active:
            self._size = self._blocks_total = self._confirmed = 0
            self._state, self._percent = "idle", 0
            self._error, self._delivered = None, False

    @property
    def active(self) -> bool:
        """Whether the current connection has an outstanding upload."""
        return self._task is not None and not self._task.done()

    def status(self) -> dict:
        """Return safe progress fields for the panel, including partial success."""
        return {"session": self.session, "enabled": self.enabled,
                "size": self._size, "blocks": self._blocks_total, "confirmed": self._confirmed,
                "state": self._state, "percent": self._percent, "error": self._error,
                "delivered": self._delivered, "revision": self._revision}

    def start(self, jpeg: bytes, *, clear: bool = False) -> asyncio.Task:
        """Start a prepared picture once, binding all writes to this connection."""
        return self._start(jpeg, clear)

    async def set_enabled(self, enabled: bool) -> dict:
        """Switch a supported screen without replacing the stored image."""
        return await self._start(None, not enabled)

    def _start(self, jpeg: bytes | None, clear: bool) -> asyncio.Task:
        client = self.client
        spec = picture_spec(client)
        if spec is None:
            raise PictureError("unsupported")
        if not client.connected:
            raise PictureError("offline")
        if self.active or client._brew_lock.locked():
            raise PictureError("busy")
        if jpeg is None:
            if spec.toggle is None:
                raise PictureError("unsupported")
        elif not MIN_BYTES <= len(jpeg) <= MAX_BYTES and not (clear and spec.legacy and jpeg == b"\0"):
            raise PictureError("invalid_image")
        self._revision += 1
        self._size = len(jpeg) if jpeg else 0
        self._blocks_total = (self._size + 50) // 51
        self._confirmed = 0
        self._state, self._percent = ("sending" if jpeg else "finishing"), 0
        self._error = None
        self._cancel = self._delivered = False
        self._task = asyncio.create_task(
            self._run(jpeg, clear, spec, client._protocol, client._client),
            name="melitta_barista.flying_picture",
        )
        return self._task

    def cancel(self) -> None:
        """Stop between complete frames without writing a completion marker."""
        if self.active and self._state == "sending":
            self._cancel = True

    async def shutdown(self) -> None:
        """Release the session reservation on entry unload."""
        if self.active:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._state = "cancelled"

    async def _run(self, jpeg, clear, spec, protocol, link) -> dict:
        try:
            async with asyncio.timeout(900):
                await self._send(jpeg, clear, spec, protocol, link)
            self._state = "complete"
            self._percent = 100
        except PictureError as err:
            self._state = "cancelled" if str(err) == "cancelled" else "failed"
            self._error = str(err)
        except TimeoutError:
            self._state = "failed"
            self._error = "activation" if self._delivered else "timeout"
        except asyncio.CancelledError:
            self._state = "cancelled"
            raise
        except Exception as err:  # noqa: BLE001 - drivers raise platform-specific errors
            _LOGGER.warning("Picture transfer interrupted (%s)", type(err).__name__)
            self._state = "failed"
            self._error = "activation" if self._delivered else "offline"
        return self.status()

    async def _send(self, jpeg, clear, spec, protocol, link) -> None:
        client = self.client
        caps = client.capabilities

        def current() -> bool:
            return (client.connected and client._protocol is protocol and client._client is link
                    and client.capabilities is caps and picture_spec(client) == spec)

        async def write(data: bytes) -> None:
            if not current():
                raise PictureError("activation" if self._delivered else "offline")
            await client._write_ble(data, send_guard=current)

        def check() -> None:
            if not current():
                raise PictureError("offline")
            if self._cancel:
                raise PictureError("cancelled")

        async def ready() -> bool:
            status = await protocol.read_status(write)
            if (not self._delivered and status and status.status_profile_key == caps.status_profile_key
                    and status.message_key == "fill_beans"):
                raise PictureError("fill_beans")
            return bool(status and status.status_profile_key == caps.status_profile_key
                        and status.is_ready)

        if client._brew_lock.locked():
            raise PictureError("busy")
        async with client._brew_lock, protocol.exclusive_transfer():
            check()
            if not await ready():
                raise PictureError("busy")
            if jpeg is not None:
                await self._blocks(jpeg, spec, protocol, check, write)
            if spec.toggle is not None:
                self.enabled = None
                home = caps.recipe_write_precondition
                value = int(not clear)
                if (home is None or not await protocol.prepare_write(write, home)
                        or not await ready()
                        or not await protocol.write_numerical(write, spec.toggle, value, single_attempt=True)
                        or await protocol.read_numerical(write, spec.toggle) != value):
                    raise PictureError("activation")
                self.enabled = bool(value)

    async def _blocks(self, jpeg, spec, protocol, check, write) -> None:
        for index, payload in enumerate(image_blocks(jpeg)):
            for attempt in range(1 if spec.legacy else 3):
                check()
                try:
                    ok = await protocol.send_and_wait_ack(
                        "HN", payload, write, retries=1, timeout=0.5 if spec.legacy else 7.5,
                        raise_on_timeout=True,
                    )
                except TimeoutError:
                    if spec.legacy or attempt == 2:
                        raise
                    continue
                if not spec.legacy:
                    await _pace(3 if index == 40 else 0.01)
                if ok:
                    break
            else:
                raise PictureError("rejected")
            self._confirmed = index + 1
            self._percent = min(99, self._confirmed * 100 // self._blocks_total)

        check()
        self._state = "finishing"
        if not await protocol.send_and_wait_ack(
            "HN", _END, write, retries=1, timeout=2.5, raise_on_timeout=True,
        ):
            raise PictureError("rejected")
        self._delivered = True
