"""Type stubs for BLE client mixin protocol (TYPE_CHECKING only)."""

from __future__ import annotations

import asyncio
from typing import Callable, Protocol

from ._ble_commands import EasyCleanRun
from .brands.base import BrandProfile, MachineCapabilities
from .const import MachineType
from .protocol import MachineRecipe, MachineStatus, MelittaProtocol


class BleClientProtocol(Protocol):
    """Protocol defining attributes available to all BLE client mixins.

    This exists solely for mypy — mixins reference self._protocol, self.connected,
    etc. which are defined in MelittaBleClient.__init__. Without this protocol,
    mypy reports attr-defined errors on every mixin method.
    """

    _protocol: MelittaProtocol
    _connected: bool
    _client: object | None
    _status: MachineStatus | None
    _status_connection: object | None
    _prompt_generation: int
    _auto_confirm_prompts: bool
    _auto_confirm_generation: int
    _auto_confirm_easy_clean: bool
    _easy_clean_run: EasyCleanRun | None
    _easy_clean_task: asyncio.Task | None
    _easy_clean_settling: tuple[object, float] | None
    _easy_clean_timer: asyncio.TimerHandle | None
    confirmation_listeners: set[Callable[[], None]]
    _brew_lock: asyncio.Lock
    _write_lock: asyncio.Lock
    _poll_task: asyncio.Task | None
    _poll_interval: float
    _recipe_retries: int
    _machine_type: MachineType | None
    _profile_names: dict[int, str]
    profile_name_read_at: dict[int, str]
    _my_coffee_read_at: dict[tuple[int, str], str]
    _profile_callbacks: list[Callable[[], None]]
    _directkey_recipes: dict[int, dict[int, MachineRecipe]]
    _recipe_refresh_callbacks: list[Callable[[int, MachineRecipe], None]]
    base_recipes: dict[int, MachineRecipe]
    recipe_cache_generation: int
    recipe_refresh_status: dict[str, int | bool] | None
    _recipe_refresh_task: asyncio.Task | None
    _cups_callbacks: list[Callable[[], None]]
    _cup_counters: dict[str, int]
    _total_cups: int | None
    _my_coffee_slots: list[dict[str, int]] | None
    _my_coffee_names: dict[int, str]
    _mycoffee_callbacks: list[Callable[[], None]]
    _brand: BrandProfile
    _firmware: str | None
    _capabilities: MachineCapabilities | None
    active_profile: int

    @property
    def connected(self) -> bool: ...
    async def _write_ble(
        self, data: bytes, *, send_guard: Callable[[], bool] | None = None,
    ) -> None: ...
    def _stop_polling(self) -> None: ...
    def start_polling(self, interval: float = ...) -> None: ...
    def _notify_profile_callbacks(self) -> None: ...
    def _notify_recipe_refresh(self, recipe_id: int, recipe: MachineRecipe) -> None: ...
    def _is_brew_ready(self) -> bool: ...
    def record_error(self, category: str, message: str) -> None: ...
    async def poll_status(self) -> MachineStatus | None: ...
    @staticmethod
    def _on_auto_confirm_done(task: asyncio.Task) -> None: ...
