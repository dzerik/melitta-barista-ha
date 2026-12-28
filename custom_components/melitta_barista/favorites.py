"""Per-machine favorites store (shared by all users of the entry).

Melitta favorites store a DirectKey or base recipe reference and an optional
snapshot.
Catalog and MyCoffee favorites follow the live recipe on the machine.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any
from uuid import uuid4

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    RECIPE_NAMES,
    DirectKeyCategory,
    MachineType,
    RecipeId,
    get_available_recipes,
    get_user_profile_count,
)
from .ui_contract import component_to_tokens, configured_recipe_identity

_LOGGER = logging.getLogger("melitta_barista")

MAX_FAVORITES = 8
MAX_LABEL_LENGTH = 40
# The storage format can hold several lists; only this one exists.
_STORAGE_LIST = "all"
DIRECTKEY_TOKENS: tuple[str, ...] = tuple(c.name.lower() for c in DirectKeyCategory)
# Models whose profile count and recipe set are known, so that both source
# kinds can be resolved. ``HC`` alone only says that recipes can be read.
_SUPPORTED_MACHINES = frozenset({MachineType.BARISTA_T, MachineType.BARISTA_TS})
_HASS_KEY = "favorites"


class FavoritesFullError(HomeAssistantError):
    """The list already holds MAX_FAVORITES entries."""


class DuplicateFavoriteError(HomeAssistantError):
    """A favorite with the same source already exists."""


class FavoriteNotFoundError(HomeAssistantError):
    """No favorite with the given id."""


class ReorderMismatchError(HomeAssistantError):
    """Reorder request does not match the current list or revision."""


class StaleRevisionError(HomeAssistantError):
    """The list changed since the caller last read it."""


class InvalidLabelError(HomeAssistantError):
    """A custom name or caption is too long."""


class NotCachedError(HomeAssistantError):
    """The recipe behind a favorite is not in the cache; nothing to snapshot."""


class UnsupportedSourceError(HomeAssistantError):
    """The source is malformed or not supported on this machine."""


class SourceUnavailableError(HomeAssistantError):
    """The stored source of a favorite does not exist on this machine."""


def catalog_sources(client: Any) -> list[str]:
    """Advertise native selectors only for an identified Nivona catalog."""
    if getattr(client.brand, "brand_slug", None) != "nivona":
        return []
    caps = getattr(client, "capabilities", None)
    if not caps or not caps.recipes:
        return []
    sources = ["catalog"]
    if caps.my_coffee_slots and client.brand.mycoffee_layout(caps.family_key) is not None:
        sources.append("mycoffee")
    return sources


def _catalog_source(client: Any, source: dict, kinds: list[str]) -> dict:
    """Match both selector and semantic key in case the machine family changed."""
    kind = source.get("kind")
    caps = client.capabilities
    if kind == "catalog":
        selector = source.get("recipe_id")
        key = source.get("name_key")
        if _is_int(selector) and key and any(
            r.recipe_id == selector and r.name_key == key for r in caps.recipes
        ):
            return {"kind": kind, "recipe_id": selector, "name_key": key}
    if kind == "mycoffee" and kind in kinds:
        index = source.get("slot")
        slots = client.my_coffee_slots or []
        if (
            _is_int(index) and 0 <= index < min(caps.my_coffee_slots, len(slots))
            and slots[index].get("enabled") in caps.mycoffee_enabled_values
        ):
            return {"kind": kind, "slot": index}
    raise UnsupportedSourceError("Unknown drink or inactive MyCoffee slot")


def supports_favorites(client: Any) -> bool:
    """Return whether this model supports either favorites protocol."""
    return bool(catalog_sources(client)) or (
        "HC" in client.brand.supported_extensions
        and getattr(client, "machine_type", None) in _SUPPORTED_MACHINES
    )


def model_pending(client: Any) -> bool:
    """Return whether the machine has yet to report its model.

    After a restart the model stays unknown until the first handshake, so
    this is a temporary state and not a missing capability.
    """
    return (
        "HC" in client.brand.supported_extensions
        and getattr(client, "machine_type", None) is None
    )


def _is_int(value: Any) -> bool:
    """Return whether the value is an integer; JSON booleans do not count."""
    return isinstance(value, int) and not isinstance(value, bool)


def validate_source(client: Any, source: Any) -> dict:
    """Normalize and check a favorite source; raise UnsupportedSourceError."""
    if not supports_favorites(client):
        raise UnsupportedSourceError("favorites are not supported on this machine")
    if not isinstance(source, dict):
        raise UnsupportedSourceError("source must be an object")
    if kinds := catalog_sources(client):
        return _catalog_source(client, source, kinds)
    kind = source.get("kind")
    if kind == "directkey":
        profile = source.get("profile")
        category = source.get("category")
        max_profile = get_user_profile_count(client.machine_type)
        if not _is_int(profile) or not 0 <= profile <= max_profile:
            raise UnsupportedSourceError(f"invalid profile: {profile!r}")
        if category not in DIRECTKEY_TOKENS:
            raise UnsupportedSourceError(f"invalid category: {category!r}")
        return {"kind": "directkey", "profile": profile, "category": category}
    if kind == "recipe":
        recipe_type = source.get("recipe_type")
        if not _is_int(recipe_type):
            raise UnsupportedSourceError(f"invalid recipe_type: {recipe_type!r}")
        try:
            recipe_id = RecipeId(200 + recipe_type)
        except ValueError:
            raise UnsupportedSourceError(
                f"unknown recipe_type: {recipe_type}"
            ) from None
        if recipe_id not in get_available_recipes(client.machine_type):
            raise UnsupportedSourceError(
                f"recipe_type {recipe_type} not available on this machine"
            )
        return {"kind": "recipe", "recipe_type": recipe_type}
    raise UnsupportedSourceError(f"invalid kind: {kind!r}")


def source_available(client: Any, source: dict) -> bool:
    """Return whether a stored source still exists on this machine.

    A recipe that is merely not cached (machine off) counts as available,
    and so does every source while the model is still unknown.
    """
    if model_pending(client):
        return True
    try:
        validate_source(client, source)
    except UnsupportedSourceError:
        return False
    return True


def build_snapshot(client: Any, source: dict) -> dict | None:
    """Snapshot the cached recipe behind a (validated) source, or None."""
    if source["kind"] in ("catalog", "mycoffee"):
        return None  # These sources are live references, without an HC snapshot.
    if source["kind"] == "directkey":
        category = DirectKeyCategory(DIRECTKEY_TOKENS.index(source["category"]))
        recipe = (client.directkey_recipes.get(source["profile"]) or {}).get(
            category
        )
    else:
        recipe = client.base_recipes.get(200 + source["recipe_type"])
    if recipe is None:
        return None
    recipe_type = recipe.recipe_type
    identity = configured_recipe_identity(recipe_type)
    if identity is not None:
        name = identity["name"]
    else:
        try:
            name = RECIPE_NAMES.get(
                RecipeId(200 + recipe_type), f"Recipe {recipe_type}"
            )
        except ValueError:
            name = f"Recipe {recipe_type}"
    return {
        "name": name,
        "recipe_type": recipe_type,
        "c1": component_to_tokens(recipe.component1),
        "c2": component_to_tokens(recipe.component2),
    }


class FavoritesStore:
    """Persistent, ordered favorites list of one machine."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Prepare an empty list; call ``async_load`` before using it."""
        self._store: Store = Store(
            hass, 1, f"{DOMAIN}.favorites.{entry_id}", atomic_writes=True
        )
        self._items: list[dict] = []
        self._listeners: list[Callable[[], None]] = []
        self.lock = asyncio.Lock()
        self._closed = False
        self._loaded = False
        self.revision: str = uuid4().hex

    def _ensure_open(self) -> None:
        if self._closed:
            raise FavoriteNotFoundError("The machine was removed")

    async def async_load(self) -> None:
        """Load the list once, sharing the initial read among concurrent callers."""
        self._ensure_open()
        if self._loaded:
            return
        async with self.lock:
            self._ensure_open()
            if not self._loaded:
                data = await self._store.async_load()
                self._ensure_open()
                scopes = (data or {}).get("scopes") or {}
                self._items = list(scopes.get(_STORAGE_LIST, []))
                self._loaded = True

    async def async_delete(self) -> None:
        """Retire existing handles and wait for pending writes before deleting."""
        self._closed = True
        self._listeners.clear()
        async with self.lock:
            await self._store.async_remove()
            self._items.clear()

    def list(self) -> list[dict]:
        """Return copies of the favorites in display order."""
        return [dict(f) for f in self._items]

    def async_subscribe(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call ``listener`` on every notification; return the unsubscriber."""
        self._listeners.append(listener)

        def _unsubscribe() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return _unsubscribe

    async def _async_commit(self) -> None:
        """Save the list under a new revision and notify the listeners."""
        # Caller holds ``lock``; save inside it so writes stay ordered.
        self.revision = uuid4().hex
        await self._store.async_save({"scopes": {_STORAGE_LIST: self._items}})
        self.async_notify()

    def async_notify(self) -> None:
        """Tell the listeners that the list or the machine behind it changed.

        The revision stays the same when only the machine changed, because
        edits based on the current list are still valid.
        """
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:  # noqa: BLE001 - a bad listener must not break writes
                _LOGGER.exception("Favorites listener failed")

    async def async_add(self, source: dict, snapshot: dict | None) -> dict:
        """Append a favorite for a validated source and return it."""
        async with self.lock:
            self._ensure_open()
            items = self._items
            if len(items) >= MAX_FAVORITES:
                raise FavoritesFullError(f"at most {MAX_FAVORITES} favorites")
            if any(f["source"] == source for f in items):
                raise DuplicateFavoriteError("favorite already exists")
            fav = {
                "id": uuid4().hex,
                "source": dict(source),
                "snapshot": snapshot,
                "created": dt_util.now().isoformat(),
            }
            items.append(fav)
            await self._async_commit()
            return dict(fav)

    async def async_remove(self, fav_id: str) -> None:
        """Remove one favorite; raise FavoriteNotFoundError if it is unknown."""
        async with self.lock:
            self._ensure_open()
            items = self._items
            for index, fav in enumerate(items):
                if fav["id"] == fav_id:
                    del items[index]
                    await self._async_commit()
                    return
            raise FavoriteNotFoundError(fav_id)

    async def async_reorder(self, ids: list[str], revision: str) -> list[dict]:
        """Apply a new order and return the list.

        Raises ReorderMismatchError unless ``ids`` holds exactly the current
        favorites and ``revision`` is the latest one.
        """
        async with self.lock:
            self._ensure_open()
            items = self._items
            if revision != self.revision:
                raise ReorderMismatchError("stale revision")
            current = {f["id"]: f for f in items}
            if len(ids) != len(items) or set(ids) != set(current):
                raise ReorderMismatchError("ids do not match the current list")
            items[:] = [current[i] for i in ids]
            await self._async_commit()
            return self.list()

    async def async_set_snapshot(self, fav_id: str, snapshot: dict | None) -> dict:
        """Replace the stored recipe values of a favorite and return it."""
        async with self.lock:
            self._ensure_open()
            for fav in self._items:
                if fav["id"] == fav_id:
                    fav["snapshot"] = snapshot
                    await self._async_commit()
                    return dict(fav)
            raise FavoriteNotFoundError(fav_id)

    async def async_set_label(
        self,
        fav_id: str,
        name: str | None,
        caption: str | None,
        revision: str,
    ) -> dict:
        """Set or clear the custom name and caption of a favorite.

        Both keys are stored only when set. ``name``: empty or ``None``
        removes the key. ``caption``: ``None`` removes the key, an empty
        text is kept as ``""`` (caption hidden).
        """
        clean_name = name.strip() if name is not None else None
        clean_caption = caption.strip() if caption is not None else None
        for label in (clean_name, clean_caption):
            if label is not None and len(label) > MAX_LABEL_LENGTH:
                raise InvalidLabelError(
                    f"at most {MAX_LABEL_LENGTH} characters"
                )
        async with self.lock:
            self._ensure_open()
            if all(f["id"] != fav_id for f in self._items):
                raise FavoriteNotFoundError(fav_id)
            if revision != self.revision:
                raise StaleRevisionError("stale revision")
            for fav in self._items:
                if fav["id"] == fav_id:
                    if clean_name:
                        fav["name"] = clean_name
                    else:
                        fav.pop("name", None)
                    if clean_caption is None:
                        fav.pop("caption", None)
                    else:
                        fav["caption"] = clean_caption
                    await self._async_commit()
                    return dict(fav)
            raise FavoriteNotFoundError(fav_id)


async def async_get_favorites_store(
    hass: HomeAssistant, entry_id: str
) -> FavoritesStore:
    """Return the one store per entry, loading it on first use."""
    stores = hass.data.setdefault(DOMAIN, {}).setdefault(_HASS_KEY, {})
    store = stores.get(entry_id)
    if store is None:
        store = FavoritesStore(hass, entry_id)
        stores[entry_id] = store
    await store.async_load()
    return store


async def async_remove_favorites_store(hass: HomeAssistant, entry_id: str) -> None:
    """Delete the favorites of a removed entry from memory and disk."""
    stores = hass.data.setdefault(DOMAIN, {}).setdefault(_HASS_KEY, {})
    store = stores.get(entry_id)
    if store is None:
        store = stores[entry_id] = FavoritesStore(hass, entry_id)
    await store.async_delete()
    if stores.get(entry_id) is store:
        del stores[entry_id]
