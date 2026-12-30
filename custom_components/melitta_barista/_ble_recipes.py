"""Recipe, profile, and cup counter operations for the BLE client (mixin)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime, timezone
from typing import TYPE_CHECKING

from bleak.exc import BleakError

if TYPE_CHECKING:
    from ._ble_typing import BleClientProtocol

    _MixinBase = BleClientProtocol
else:
    _MixinBase = object

from .const import (
    CUP_COUNTER_BASE_ID,
    CUP_COUNTER_RECIPES,
    DIRECTKEY_OFFSET,
    DIRECTKEY_PROFILE_MULTIPLIER,
    DirectKeyCategory,
    PROFILE_NAMES,
    RECIPE_NAMES,
    MachineType,
    STANDARD_RECIPE_FIELDS,
    TOTAL_CUPS_ID,
    USER_ACTIVITY_IDS,
    USER_NAME_IDS,
    get_directkey_id,
    get_available_recipes,
    get_user_profile_count,
)
from .protocol import CommandAborted, MachineRecipe, RecipeComponent

_LOGGER = logging.getLogger("melitta_barista")
_RECIPE_REFRESH_TIMEOUT = 60.0


# Param keys (and `<key>_offset` attribute names on RecipeFieldLayout)
# that the MyCoffee bulk-read pulls per slot. Single source of truth
# also used by `sensor.py` to decide which sensors to register. Only
# params present in the family layout are read / exposed — see
# `mycoffee_layout()` for per-family offsets. The exposed set is
# intentionally narrow:
#
# - 4 amounts (coffee / water / milk / milk_foam): the most informative
#   numeric params per slot. The 900 / 1030 / 1040 families that use
#   per-fluid temperature offsets instead of a single `temperature`
#   one still expose all four amounts.
# - enabled: the model-specific raw slot flag.
# - strength (code 0..N): bean strength selector inside the slot.
# - temperature (code 0..3): single-byte families (600/700/79x/8000)
#   have one offset; multi-fluid families (900/1030/1040) have none
#   and the param is silently skipped.
_MYCOFFEE_AMOUNT_PARAMS: tuple[str, ...] = (
    "coffee_amount",
    "water_amount",
    "milk_amount",
    "milk_foam_amount",
    "enabled",
    "strength",
    "temperature",
)


def _patched_component(
    original: RecipeComponent, changes: dict[str, int], *, first: bool, dual_hopper: bool,
) -> RecipeComponent | None:
    """Only overwrite known, reversible fields of a valid stored component."""
    for name, value in changes.items():
        if type(value) is not int:
            return None
        if name == "portion":
            if not 0 <= value <= 50:
                return None
            continue
        tokens = STANDARD_RECIPE_FIELDS.get(name)
        if not tokens or value not in tokens.values():
            return None
        stored = getattr(original, name)
        if value != stored and (
            stored not in tokens.values() or (name == "blend" and not dual_hopper)
        ):
            return None
    updated = replace(original, **changes)
    for component in (original, updated):
        if first and not component.process:
            return None
        if not 0 <= component.portion <= 50 or bool(component.process) != bool(component.portion):
            return None
    return updated


class BleRecipesMixin(_MixinBase):
    """Mixin providing recipe, profile, and cup counter operations."""

    # Recipe operations

    async def read_recipe(self, recipe_id: int) -> MachineRecipe | None:
        """Read a recipe by BLE id; base-recipe reads also fill ``base_recipes``.

        Non-base ids (DirectKey per-profile slots, the temp freestyle
        recipe) pass through untouched — only ids present in
        ``RECIPE_NAMES`` enter the client-side cache.
        """
        if not self.connected:
            return None
        recipe = await self._protocol.read_recipe(self._write_ble, recipe_id)
        if recipe is not None and recipe_id in RECIPE_NAMES:
            self.store_base_recipe(recipe_id, recipe)
        return recipe

    def store_base_recipe(self, recipe_id: int, recipe: MachineRecipe) -> None:
        """Store a raw base recipe in ``base_recipes`` and bump the generation.

        The cache (UI Contract §7.1 Zone I-A0) keeps raw ``MachineRecipe``/
        ``RecipeComponent`` objects keyed by plain ``RecipeId`` int so the
        UI-contract builder and panel API can serve compositions without
        depending on entity-private state. ``recipe_cache_generation`` is
        a ``contract_fingerprint`` input — it moves on every (re)fill.
        """
        self.base_recipes[int(recipe_id)] = recipe
        self.recipe_cache_generation += 1

    def _notify_recipe_refresh(self, recipe_id: int, recipe: MachineRecipe) -> None:
        """Publish a confirmed read to the cache first, then to entity listeners."""
        for callback in tuple(self._recipe_refresh_callbacks):
            try:
                callback(recipe_id, recipe)
            except Exception:  # noqa: BLE001 - isolate subscribers
                _LOGGER.exception("Error in recipe refresh callback")

    def _store_refreshed_base_recipe(
        self, recipe_id: int, recipe: MachineRecipe,
    ) -> None:
        """Keep both recipe caches current after reads, resets and brew preparation.

        Registered first in ``MelittaBleClient.__init__`` so entity
        subscribers of the same callback list see an up-to-date cache.
        Base ids refresh ``base_recipes``; DirectKey ids (302-388) are
        routed back into the per-profile ``_directkey_recipes`` cache so
        the panel editor's reset-to-default flow observes fresh factory
        values without waiting for a reconnect preload.
        """
        if recipe_id in RECIPE_NAMES:
            self.store_base_recipe(recipe_id, recipe)
            return
        offset = recipe_id - DIRECTKEY_OFFSET
        if offset < 0:
            return
        profile_id, cat_value = divmod(offset, DIRECTKEY_PROFILE_MULTIPLIER)
        if profile_id > 8 or cat_value > max(DirectKeyCategory):
            return
        category = DirectKeyCategory(cat_value)
        self._directkey_recipes.setdefault(profile_id, {})[category] = recipe
        self._notify_profile_callbacks()

    # Profile name management

    async def read_profile_name(self, profile_id: int) -> str | None:
        """Read profile name by ID. Profile 0 is always 'My Coffee'."""
        if profile_id == 0:
            return PROFILE_NAMES[0]
        if profile_id not in USER_NAME_IDS:
            _LOGGER.warning("Invalid profile_id %d", profile_id)
            return None
        if not self.connected:
            return None
        return await self._protocol.read_alphanumeric(
            self._write_ble, USER_NAME_IDS[profile_id],
        )

    async def read_all_profile_names(self) -> dict[int, str]:
        """Read all profile names. Returns {profile_id: name}."""
        if not self.connected:
            return {}
        count = get_user_profile_count(self._machine_type)
        result: dict[int, str] = {0: PROFILE_NAMES[0]}
        for i in range(1, count + 1):
            if i not in USER_NAME_IDS:
                continue
            try:
                name = await self._protocol.read_alphanumeric(
                    self._write_ble, USER_NAME_IDS[i],
                )
                if name:
                    result[i] = name
                else:
                    result[i] = f"Profile {i}"
            except (BleakError, OSError, asyncio.TimeoutError):
                _LOGGER.debug("Failed to read name for profile %d", i)
                result[i] = f"Profile {i}"
        return result

    async def write_profile_name(self, profile_id: int, name: str) -> bool:
        """Write profile name. Profile 0 cannot be renamed."""
        if profile_id == 0:
            _LOGGER.warning("Cannot rename default profile 0")
            return False
        if profile_id not in USER_NAME_IDS:
            _LOGGER.warning("Invalid profile_id %d", profile_id)
            return False
        if not self.connected:
            return False
        return await self._protocol.write_alphanumeric(
            self._write_ble, USER_NAME_IDS[profile_id], name,
        )

    # Profile activity

    async def read_profile_activity(self, profile_id: int) -> int | None:
        """Read profile activity value (numerical)."""
        if profile_id == 0:
            return None
        if profile_id not in USER_ACTIVITY_IDS:
            _LOGGER.warning("Invalid profile_id %d for activity", profile_id)
            return None
        if not self.connected:
            return None
        return await self._protocol.read_numerical(
            self._write_ble, USER_ACTIVITY_IDS[profile_id],
        )

    async def write_profile_activity(self, profile_id: int, value: int) -> bool:
        """Write profile activity value (numerical)."""
        if profile_id == 0:
            _LOGGER.warning("Cannot write activity for default profile 0")
            return False
        if profile_id not in USER_ACTIVITY_IDS:
            _LOGGER.warning("Invalid profile_id %d for activity", profile_id)
            return False
        if not self.connected:
            return False
        return await self._protocol.write_numerical(
            self._write_ble, USER_ACTIVITY_IDS[profile_id], value,
        )

    # Profile recipe management

    async def read_profile_recipe(
        self, profile_id: int, category: DirectKeyCategory,
    ) -> MachineRecipe | None:
        """Read recipe for a profile and category via DirectKey."""
        if not self.connected:
            return None
        recipe_id = get_directkey_id(profile_id, category)
        return await self._protocol.read_recipe(self._write_ble, recipe_id)

    async def read_all_profile_recipes(
        self, profile_id: int,
    ) -> dict[DirectKeyCategory, MachineRecipe]:
        """Read all recipes for a profile via DirectKey."""
        if not self.connected:
            return {}
        result: dict[DirectKeyCategory, MachineRecipe] = {}
        for cat in DirectKeyCategory:
            recipe_id = get_directkey_id(profile_id, cat)
            try:
                recipe = await self._protocol.read_recipe(
                    self._write_ble, recipe_id,
                )
                if recipe:
                    result[cat] = recipe
            except (BleakError, OSError, asyncio.TimeoutError):
                _LOGGER.debug(
                    "Failed to read recipe for profile %d, category %s",
                    profile_id, cat.name,
                )
        return result

    async def write_profile_recipe(
        self,
        profile_id: int,
        category: DirectKeyCategory,
        component1: RecipeComponent,
        component2: RecipeComponent,
        *,
        preserve_hidden_fields: bool = False,
    ) -> bool:
        """Write recipe for a profile and category via DirectKey.

        Read the current recipe to preserve its type. Editors that do not
        expose hopper/reserved fields set ``preserve_hidden_fields`` to keep
        those bytes from both saved components, refusing an unreadable slot.
        """
        if not self.connected:
            return False
        if self._brew_lock.locked():
            _LOGGER.warning("Brew in progress, cannot save recipe")
            return False

        recipe_id = get_directkey_id(profile_id, category)

        was_polling = self._poll_task is not None and not self._poll_task.done()
        async with self._brew_lock:
            self._stop_polling()
            try:
                current = None
                for attempt in range(self._recipe_retries):
                    current = await self._protocol.read_recipe(self._write_ble, recipe_id)
                    if current:
                        break
                    _LOGGER.debug("Read recipe %d attempt %d failed, retrying", recipe_id, attempt + 1)
                    await asyncio.sleep(0.3)

                from .const import DIRECTKEY_DEFAULT_RECIPE_TYPE

                if current:
                    recipe_type = current.recipe_type
                    if preserve_hidden_fields:
                        component1 = replace(
                            component1, blend=current.component1.blend,
                            reserve=current.component1.reserve,
                        )
                        component2 = replace(
                            component2, blend=current.component2.blend,
                            reserve=current.component2.reserve,
                        )
                elif preserve_hidden_fields:
                    _LOGGER.error(
                        "Cannot read recipe %d; refusing to overwrite saved settings",
                        recipe_id,
                    )
                    return False
                else:
                    recipe_type = DIRECTKEY_DEFAULT_RECIPE_TYPE.get(category, 0)
                    _LOGGER.warning(
                        "Cannot read recipe %d, using default recipe_type=%d for %s",
                        recipe_id, recipe_type, category.name,
                    )

                _LOGGER.debug(
                    "Writing DK recipe id=%d type=%d (profile=%d, %s)",
                    recipe_id, recipe_type, profile_id, category.name,
                )

                result = False
                for attempt in range(self._recipe_retries):
                    result = await self._protocol.write_recipe(
                        self._write_ble, recipe_id, recipe_type,
                        component1, component2,
                    )
                    if result:
                        break
                    _LOGGER.warning(
                        "Write recipe %d attempt %d failed (ACK timeout)",
                        recipe_id, attempt + 1,
                    )
                    await asyncio.sleep(0.5)

                if result:
                    _LOGGER.debug(
                        "Written DirectKey recipe id=%d (profile=%d, %s)",
                        recipe_id, profile_id, category.name,
                    )
                    await asyncio.sleep(0.3)
                    updated = await self._protocol.read_recipe(
                        self._write_ble, recipe_id,
                    )
                    if updated:
                        if profile_id not in self._directkey_recipes:
                            self._directkey_recipes[profile_id] = {}
                        self._directkey_recipes[profile_id][category] = updated
                        self._notify_profile_callbacks()
                else:
                    _LOGGER.error(
                        "Write recipe %d failed after %d attempts (profile=%d, %s)",
                        recipe_id, self._recipe_retries, profile_id, category.name,
                    )
                return result
            except (BleakError, OSError, asyncio.TimeoutError):
                _LOGGER.exception(
                    "BLE error writing DirectKey recipe id=%d", recipe_id,
                )
                return False
            finally:
                if was_polling and self.connected:
                    self.start_polling(interval=self._poll_interval)

    async def update_base_recipe(
        self, recipe_id: int, changes1: dict[str, int], changes2: dict[str, int],
    ) -> tuple[MachineRecipe, MachineRecipe, MachineRecipe | None] | None:
        """Read, patch once, then return the original, intended and observed records."""
        connection, protocol = self._client, self._protocol
        caps, model = self._capabilities, self._machine_type
        if (
            not (changes1 or changes2) or self._brew_lock.locked()
            or caps is None or not caps.supports_recipe_writes
            or not caps.matches_model(model) or recipe_id not in get_available_recipes(model)
            or not {"HC", "HJ"} <= self._brand.supported_extensions
        ):
            return None

        def same_session() -> bool:
            return (
                self.connected and self._client is connection and self._protocol is protocol
                and self._capabilities is caps and self._machine_type == model
            )

        def eligible() -> bool:
            return (
                same_session() and self._status_connection is connection
                and self.status is not None and self.status.is_ready
                and not protocol.awaiting_action_status
                and protocol.has_recent_status(self._poll_interval + 2)
            )

        # A status change may veto the first packet, never split a frame.
        started = False

        async def write(data: bytes) -> None:
            nonlocal started
            await self._write_ble(data, send_guard=same_session if started else eligible)
            started = True

        if not eligible():
            return None
        async with self._brew_lock:
            was_polling = self._poll_task is not None and not self._poll_task.done()
            self._stop_polling()
            try:
                before = await self._read_recipe_with_retries(recipe_id, self._recipe_retries, guard=eligible)
                if before is None or before.recipe_id != recipe_id or not eligible():
                    return None
                dual = model == MachineType.BARISTA_TS
                one = _patched_component(before.component1, changes1, first=True, dual_hopper=dual)
                two = _patched_component(before.component2, changes2, first=False, dual_hopper=dual)
                if one is None or two is None:
                    return None
                expected = replace(before, component1=one, component2=two)
                if expected == before:
                    self._notify_recipe_refresh(recipe_id, before)
                    return before, expected, before

                try:
                    acknowledged = await protocol.write_recipe(
                        write, recipe_id, before.recipe_type, one, two, send_guard=eligible,
                    )
                except (BleakError, OSError, asyncio.TimeoutError):
                    if started:
                        return before, expected, None
                    raise
                if not acknowledged and not started:
                    return None
                # A lost ACK is inconclusive. Never repeat a persistent write.
                await asyncio.sleep(0.3)
                after = await self._read_recipe_with_retries(
                    recipe_id, self._recipe_retries, guard=same_session,
                )
                if not same_session() or (after is not None and after.recipe_id != recipe_id):
                    return before, expected, None
                if after is not None:
                    self._notify_recipe_refresh(recipe_id, after)
                return before, expected, after
            except (BleakError, OSError, asyncio.TimeoutError):
                _LOGGER.exception("BLE error writing recipe id=%d", recipe_id)
                return None
            finally:
                if was_polling and self.connected and self._client is connection:
                    self.start_polling(interval=self._poll_interval)

    async def reset_profile_recipe(
        self, profile_id: int, category: DirectKeyCategory,
    ) -> bool:
        """Reset profile recipe to default (copy from profile 0)."""
        if profile_id == 0:
            _LOGGER.warning("Cannot reset default profile 0 recipe")
            return False
        if not self.connected:
            return False
        if self._brew_lock.locked():
            _LOGGER.warning("Brew in progress, cannot reset recipe")
            return False

        was_polling = self._poll_task is not None and not self._poll_task.done()
        async with self._brew_lock:
            self._stop_polling()
            try:
                default_id = get_directkey_id(0, category)
                default_recipe = await self._protocol.read_recipe(
                    self._write_ble, default_id,
                )
                if not default_recipe:
                    _LOGGER.error(
                        "Cannot read default recipe for category %s", category.name,
                    )
                    return False
                target_id = get_directkey_id(profile_id, category)
                return await self._protocol.write_recipe(
                    self._write_ble, target_id, default_recipe.recipe_type,
                    default_recipe.component1, default_recipe.component2,
                )
            finally:
                if was_polling and self.connected:
                    self.start_polling(interval=self._poll_interval)

    async def update_profile_recipe(
        self,
        profile_id: int,
        category: DirectKeyCategory,
        *,
        process: int | None = None,
        shots: int | None = None,
        blend: int | None = None,
        intensity: int | None = None,
        aroma: int | None = None,
        temperature: int | None = None,
        portion_ml: int | None = None,
    ) -> bool:
        """Update individual parameters of a profile recipe (component 1)."""
        if not self.connected:
            return False
        if self._brew_lock.locked():
            _LOGGER.warning("Brew in progress, cannot update recipe")
            return False

        was_polling = self._poll_task is not None and not self._poll_task.done()
        async with self._brew_lock:
            self._stop_polling()
            try:
                recipe_id = get_directkey_id(profile_id, category)
                current = await self._protocol.read_recipe(self._write_ble, recipe_id)
                if not current:
                    _LOGGER.error(
                        "Cannot read current recipe for profile %d, category %s",
                        profile_id, category.name,
                    )
                    return False
                c = current.component1
                updated = RecipeComponent(
                    process=process if process is not None else c.process,
                    shots=shots if shots is not None else c.shots,
                    blend=blend if blend is not None else c.blend,
                    intensity=intensity if intensity is not None else c.intensity,
                    aroma=aroma if aroma is not None else c.aroma,
                    temperature=temperature if temperature is not None else c.temperature,
                    portion=portion_ml // 5 if portion_ml is not None else c.portion,
                    reserve=c.reserve,
                )
                return await self._protocol.write_recipe(
                    self._write_ble, recipe_id, current.recipe_type,
                    updated, current.component2,
                )
            finally:
                if was_polling and self.connected:
                    self.start_polling(interval=self._poll_interval)

    async def copy_profile_recipe(
        self,
        from_profile: int,
        to_profile: int,
        category: DirectKeyCategory,
    ) -> bool:
        """Copy a recipe from one profile to another."""
        if not self.connected:
            return False
        if self._brew_lock.locked():
            _LOGGER.warning("Brew in progress, cannot copy recipe")
            return False

        was_polling = self._poll_task is not None and not self._poll_task.done()
        async with self._brew_lock:
            self._stop_polling()
            try:
                source_id = get_directkey_id(from_profile, category)
                source = await self._protocol.read_recipe(self._write_ble, source_id)
                if not source:
                    _LOGGER.error(
                        "Cannot read source recipe from profile %d, category %s",
                        from_profile, category.name,
                    )
                    return False
                target_id = get_directkey_id(to_profile, category)
                return await self._protocol.write_recipe(
                    self._write_ble, target_id, source.recipe_type,
                    source.component1, source.component2,
                )
            finally:
                if was_polling and self.connected:
                    self.start_polling(interval=self._poll_interval)

    async def reset_all_profile_recipes(self, profile_id: int) -> bool:
        """Reset all recipes of a profile to defaults (from profile 0)."""
        if profile_id == 0:
            _LOGGER.warning("Cannot reset default profile 0 recipes")
            return False
        if not self.connected:
            return False
        all_ok = True
        for cat in DirectKeyCategory:
            try:
                if not await self.reset_profile_recipe(profile_id, cat):
                    all_ok = False
            except (BleakError, OSError, asyncio.TimeoutError):
                _LOGGER.debug(
                    "Failed to reset recipe for profile %d, category %s",
                    profile_id, cat.name,
                )
                all_ok = False
        return all_ok

    # Profile data bulk read

    async def read_profile_data(self, *, retries: int = 1) -> int:
        """Refresh profiles without deleting slots whose reads fail.

        Gated on HC support: brands without recipe-read (e.g. Nivona)
        return immediately. Return the number of successful recipe reads;
        retained cached slots are not counted as freshly read.
        """
        if not self.connected:
            return 0
        if "HC" not in self._brand.supported_extensions:
            return 0
        profile_count = get_user_profile_count(self._machine_type)
        for i in range(1, profile_count + 1):
            if i in USER_NAME_IDS:
                try:
                    name = await self._protocol.read_alphanumeric(
                        self._write_ble, USER_NAME_IDS[i],
                    )
                    if name:
                        self._profile_names[i] = name
                        self.profile_name_read_at[i] = datetime.now(timezone.utc).isoformat()
                except (BleakError, OSError, asyncio.TimeoutError):
                    _LOGGER.debug("Failed to read name for profile %d", i)

        refreshed = 0
        for pid in range(0, profile_count + 1):
            recipes = self._directkey_recipes.setdefault(pid, {})
            for cat in DirectKeyCategory:
                dk_id = get_directkey_id(pid, cat)
                recipe = await self._read_recipe_with_retries(dk_id, retries)
                if recipe is not None:
                    recipes[cat] = recipe
                    refreshed += 1
                    self.recipe_cache_generation += 1

        _LOGGER.info(
            "Read %d/%d DirectKey recipes; keeping previously cached slots on failure",
            refreshed, (profile_count + 1) * len(DirectKeyCategory),
        )
        self._notify_profile_callbacks()
        return refreshed

    async def _read_recipe_with_retries(
        self, recipe_id: int, attempts: int, *, guard: Callable[[], bool] | None = None,
    ) -> MachineRecipe | None:
        """Retry a bounded number of reads without changing an existing cache."""
        async def guarded_write(data: bytes) -> None:
            await self._write_ble(data, send_guard=guard)

        writer = guarded_write if guard else self._write_ble
        for _ in range(max(1, min(attempts, self._recipe_retries))):
            if not self.connected or (guard is not None and not guard()):
                break
            try:
                recipe = await self._protocol.read_recipe(writer, recipe_id)
                if recipe is not None:
                    return recipe
            except CommandAborted:
                break
            except (BleakError, OSError, asyncio.TimeoutError):
                _LOGGER.debug("Failed to read recipe %d", recipe_id, exc_info=True)
        return None

    async def refresh_recipes(self) -> dict[str, int | bool] | None:
        """Reload device recipes once for concurrent callers, retaining failed slots.

        Return fresh/expected read counts, or ``None`` when the machine is
        disconnected, busy, or does not support recipe reads. Cancelling a
        caller leaves the shared refresh running; disconnect stops it.
        """
        task = self._recipe_refresh_task
        if task is not None and not task.done():
            return await asyncio.shield(task)
        if (
            not self.connected
            or "HC" not in self._brand.supported_extensions
            or self._brew_lock.locked()
            or not self._is_brew_ready()
        ):
            return None
        task = self._recipe_refresh_task = asyncio.create_task(
            self._refresh_recipe_cache(),
        )
        return await asyncio.shield(task)

    async def _refresh_recipe_cache(self) -> dict[str, int | bool] | None:
        """Serialize an explicit refresh with brewing and notify cache consumers."""
        async with self._brew_lock:
            if not self.connected or not self._is_brew_ready():
                return None
            was_polling = self._poll_task is not None and not self._poll_task.done()
            self._stop_polling()
            try:
                base_ids = get_available_recipes(self._machine_type)
                base_updated = 0
                directkey_updated = 0
                profile_count = get_user_profile_count(self._machine_type)
                directkey_expected = (
                    profile_count + 1
                ) * len(DirectKeyCategory)
                try:
                    async with asyncio.timeout(_RECIPE_REFRESH_TIMEOUT):
                        for recipe_id in base_ids:
                            recipe = await self._read_recipe_with_retries(
                                int(recipe_id), self._recipe_retries,
                            )
                            if recipe is None:
                                continue
                            self._notify_recipe_refresh(int(recipe_id), recipe)
                            base_updated += 1
                        for profile_id in range(profile_count + 1):
                            for category in DirectKeyCategory:
                                recipe = await self._read_recipe_with_retries(
                                    get_directkey_id(profile_id, category),
                                    self._recipe_retries,
                                )
                                if recipe is None:
                                    continue
                                self._directkey_recipes.setdefault(profile_id, {})[
                                    category
                                ] = recipe
                                directkey_updated += 1
                                self.recipe_cache_generation += 1
                except asyncio.TimeoutError:
                    _LOGGER.warning("Recipe refresh time budget reached; retaining cached slots")
                self._notify_profile_callbacks()
                result = {
                    "base_updated": base_updated,
                    "base_expected": len(base_ids),
                    "directkey_updated": directkey_updated,
                    "directkey_expected": directkey_expected,
                    "complete": (
                        base_updated == len(base_ids)
                        and directkey_updated == directkey_expected
                    ),
                }
                self.recipe_refresh_status = result
                log = _LOGGER.info if result["complete"] else _LOGGER.warning
                log(
                    "Recipe refresh: base %d/%d, DirectKey %d/%d; failed reads keep cached data",
                    base_updated, len(base_ids), directkey_updated, directkey_expected,
                )
                return result
            finally:
                if was_polling and self.connected:
                    self.start_polling(interval=self._poll_interval)

    # Cup counters

    async def read_cup_counters(self) -> bool:
        """Read cup counters from the machine (HR IDs 100-123 + 150).

        Cup counter IDs are Melitta-specific. For brands without HC
        recipe support (e.g. Nivona), this is a no-op.
        """
        if not self.connected:
            return False
        if "HC" not in self._brand.supported_extensions:
            return False
        connection = self._client
        counters: dict[str, int] = {}
        for offset, name in CUP_COUNTER_RECIPES.items():
            if not self.connected or self._client is not connection:
                return False
            try:
                val = await self._protocol.read_numerical(
                    self._write_ble, CUP_COUNTER_BASE_ID + offset,
                )
                if val is not None:
                    counters[name] = val
            except (BleakError, OSError, asyncio.TimeoutError):
                _LOGGER.debug("Failed to read cup counter for %s (id=%d)",
                              name, CUP_COUNTER_BASE_ID + offset)
        try:
            total = await self._protocol.read_numerical(
                self._write_ble, TOTAL_CUPS_ID,
            )
        except (BleakError, OSError, asyncio.TimeoutError):
            total = None
        if not self.connected or self._client is not connection:
            return False
        self._cup_counters = counters
        self._total_cups = total
        _LOGGER.debug("Cup counters: total=%s, per_recipe=%s", total, counters)
        for cb in self._cups_callbacks:
            try:
                cb()
            except Exception:  # noqa: BLE900 — callback from user code
                _LOGGER.exception("Error in cups callback")
        return True

    async def read_mycoffee_slots(self) -> bool:
        """Read numeric MyCoffee parameters and supported owner-programmed names.

        Nivona-only: Melitta has its own MyCoffee scheme that goes
        through DirectKey IDs and doesn't share these registers. For
        Nivona, MyCoffee slot N lives at
        ``MY_COFFEE_BASE_REGISTER + N * MY_COFFEE_SLOT_STRIDE``, with
        per-family byte offsets describing which slot field is at which
        sub-register; the layout comes from
        ``brand.mycoffee_layout(family_key)``.

        Publish the raw numeric fields and optional UTF-16LE names together
        after reading the current connection. Failed fields are omitted.
        """
        if not self.connected:
            return False
        caps = self._capabilities
        if caps is None or caps.my_coffee_slots <= 0:
            return False

        # Brand-agnostic MyCoffee read: ask the profile for the layout.
        # Brands without a contiguous MyCoffee register block (e.g.
        # Melitta — DirectKey-per-slot) return None and we skip.
        layout = self._brand.mycoffee_layout(caps.family_key)
        if layout is None:
            return False

        # (param_key, layout-attr) pairs — single source of truth shared
        # with sensor.py via `_MYCOFFEE_AMOUNT_PARAMS`.
        param_specs = [
            (param_key, getattr(layout, f"{param_key}_offset"))
            for param_key in _MYCOFFEE_AMOUNT_PARAMS
        ]

        connection = self._client
        protocol = self._protocol
        names: dict[int, str] = {}
        slots: list[dict[str, int]] = [
            {} for _ in range(caps.my_coffee_slots)
        ]
        read_at: dict[tuple[int, str], str] = {}
        for slot in range(caps.my_coffee_slots):
            for param_key, offset in param_specs:
                if not self.connected or self._client is not connection:
                    return False
                if offset is None:
                    continue
                register = self._brand.mycoffee_register(slot, offset)
                if register is None:
                    continue
                try:
                    val = await protocol.read_numerical(
                        self._write_ble, register,
                    )
                except (BleakError, OSError, asyncio.TimeoutError):
                    _LOGGER.debug(
                        "MyCoffee read failed for slot %d %s (register %d)",
                        slot, param_key, register,
                    )
                    continue
                if val is not None:
                    slots[slot][param_key] = val
                    read_at[slot, param_key] = datetime.now(timezone.utc).isoformat()
            if (
                caps.mycoffee_named_slot_flag is None
                or slots[slot].get("enabled") != caps.mycoffee_named_slot_flag
                or layout.name_offset is None
            ):
                continue
            if not self.connected or self._client is not connection:
                return False
            register = self._brand.mycoffee_register(slot, layout.name_offset)
            if register is None:
                continue
            try:
                name = await protocol.read_alphanumeric(
                    self._write_ble, register, utf16_le=True, timeout=3.0,
                )
            except (BleakError, OSError, asyncio.TimeoutError):
                _LOGGER.debug("MyCoffee label read failed for slot %d", slot)
            else:
                if name:
                    names[slot] = name

        if not self.connected or self._client is not connection or self._capabilities is not caps:
            return False
        self._my_coffee_slots = slots
        self._my_coffee_read_at = read_at
        self._my_coffee_names = names
        _LOGGER.debug("MyCoffee slot cache populated: %s", slots)
        for cb in self._mycoffee_callbacks:
            try:
                cb()
            except Exception:  # noqa: BLE001 — never propagate from a callback
                _LOGGER.exception("Error in mycoffee callback")
        return True
