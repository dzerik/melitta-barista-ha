"""Settings and alphanumeric read/write operations for the BLE client (mixin)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from functools import partial
from typing import TYPE_CHECKING

from bleak.exc import BleakError

from .const import USER_NAME_IDS

if TYPE_CHECKING:
    from ._ble_typing import BleClientProtocol

    _MixinBase = BleClientProtocol
else:
    _MixinBase = object

_LOGGER = logging.getLogger("melitta_barista")


class BleSettingsMixin(_MixinBase):
    """Mixin providing settings and alphanumeric read/write."""

    # Numerical settings

    async def read_setting(
        self, setting_id: int, *, send_guard: Callable[[], bool] | None = None,
    ) -> int | None:
        """Read a setting only when its model-specific meaning is known."""
        caps = self._capabilities
        if not self.connected or not self._brand.can_read_setting(caps, setting_id):
            return None
        if caps is not None and (self._firmware, setting_id) in caps.unsupported_firmware_setting_reads:
            _LOGGER.debug("Skipping unsupported HR id=%d on %s (%s)", setting_id, caps.model_name, self._firmware)
            return None
        writer = partial(self._write_ble, send_guard=send_guard) if send_guard else self._write_ble
        return await self._protocol.read_numerical(writer, setting_id)

    async def read_statistic(
        self, stat_id: int, *, send_guard: Callable[[], bool] | None = None,
    ) -> int | None:
        """Read an unmodified HR value declared by the current model's statistics."""
        caps = self._capabilities
        if not self.connected or caps is None or not any(
            descriptor.stat_id == stat_id for descriptor in caps.stats
        ):
            return None
        if (self._firmware, stat_id) in caps.unsupported_firmware_stats:
            return None
        writer = partial(self._write_ble, send_guard=send_guard) if send_guard else self._write_ble
        return await self._protocol.read_numerical(writer, stat_id)

    async def write_setting(
        self, setting_id: int, value: int, *, send_guard: Callable[[], bool] | None = None,
    ) -> bool:
        """Validate settings and serialize preparation; guarded writes get a single attempt."""
        if not self.connected:
            return False
        value = self._brand.validate_setting(self._capabilities, setting_id, value)
        if send_guard is not None:
            writer = partial(self._write_ble, send_guard=send_guard)
            async with self._brew_lock:
                if not await self._prepare_recipe_write(writer):
                    return False
                return await self._protocol.write_numerical(
                    writer, setting_id, value, single_attempt=True,
                )
        if self._capabilities and self._capabilities.recipe_write_precondition is not None:
            async with self._brew_lock:
                if not await self._prepare_recipe_write():
                    return False
                return await self._protocol.write_numerical(self._write_ble, setting_id, value)
        return await self._protocol.write_numerical(self._write_ble, setting_id, value)

    # Alphanumeric operations

    async def read_alpha(self, value_id: int) -> str | None:
        if not self.connected:
            return None
        return await self._protocol.read_alphanumeric(self._write_ble, value_id)

    async def write_alpha(self, value_id: int, value: str) -> bool:
        if not self.connected:
            return False
        if self._brew_lock.locked():
            _LOGGER.warning("Brew in progress, cannot write alpha")
            return False
        was_polling = self._poll_task is not None and not self._poll_task.done()
        async with self._brew_lock:
            self._stop_polling()
            try:
                result = await self._protocol.write_alphanumeric(
                    self._write_ble, value_id, value,
                )
                if result:
                    for pid, name_id in USER_NAME_IDS.items():
                        if name_id == value_id:
                            self._profile_names[pid] = value
                            self.profile_name_read_at.pop(pid, None)
                            self._notify_profile_callbacks()
                            break
                return result
            except (BleakError, OSError, asyncio.TimeoutError):
                _LOGGER.exception("BLE error writing alpha id=%d", value_id)
                return False
            finally:
                if was_polling and self.connected:
                    self.start_polling(interval=self._poll_interval)
