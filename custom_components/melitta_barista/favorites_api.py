"""WebSocket commands for the per-machine favorites list.

Rights: none of these commands is ``require_admin``. Favorites are one
shared list per machine that every user of the dashboard can edit, in the
same way every user may call the open services ``brew_directkey`` and
``save_directkey``. Contrast with the sommelier favorites, which are
admin-only because they belong to the AI recipe database.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import DOMAIN, DirectKeyCategory, RecipeId
from .favorites import (
    MAX_FAVORITES,
    SCOPE_ALL,
    DuplicateFavoriteError,
    FavoriteNotFoundError,
    FavoritesFullError,
    FavoritesStore,
    InvalidLabelError,
    NotCachedError,
    ReorderMismatchError,
    UnsupportedSourceError,
    async_get_favorites_store,
    build_snapshot,
    supports_favorites,
    validate_source,
)
from .panel_api import _send_versioned
from .sommelier_api import _resolve_brew_client

_LOGGER = logging.getLogger("melitta_barista")

SCHEMA_VERSION = 1
_FLAG = "favorites_ws_registered"

# Store exception -> websocket error code. The single place of the mapping.
_ERROR_CODES: tuple[tuple[type[HomeAssistantError], str], ...] = (
    (FavoritesFullError, "favorites_full"),
    (DuplicateFavoriteError, "duplicate"),
    (FavoriteNotFoundError, "not_found"),
    (ReorderMismatchError, "invalid_order"),
    (InvalidLabelError, "invalid_label"),
    (NotCachedError, "not_cached"),
    (UnsupportedSourceError, "unsupported"),
)

_Handler = Callable[[HomeAssistant, Any, dict], Awaitable[None]]


def _payload(store: FavoritesStore) -> dict[str, Any]:
    return {
        "favorites": store.list(SCOPE_ALL),
        "revision": store.revision,
        "max": MAX_FAVORITES,
    }


def _guarded(func: Callable[..., Awaitable[None]]) -> _Handler:
    """Resolve client + store, gate on brand support, map store errors.

    The wrapped function receives ``(connection, msg, client, store)``.
    """

    @functools.wraps(func)
    async def wrapper(hass: HomeAssistant, connection: Any, msg: dict) -> None:
        client, err = _resolve_brew_client(hass, msg)
        if err is not None:
            connection.send_error(msg["id"], *err)
            return
        if not supports_favorites(client):
            connection.send_error(
                msg["id"], "unsupported", "Favorites are not supported on this machine"
            )
            return
        store = await async_get_favorites_store(hass, msg["entry_id"])
        try:
            await func(connection, msg, client, store)
        except HomeAssistantError as exc:
            for exc_type, code in _ERROR_CODES:
                if isinstance(exc, exc_type):
                    connection.send_error(msg["id"], code, str(exc))
                    return
            raise

    return wrapper


async def _subscribe(connection: Any, msg: dict, client: Any, store: FavoritesStore):
    msg_id = msg["id"]

    @callback
    def _push() -> None:
        connection.send_message(
            websocket_api.event_message(
                msg_id, {"schema_version": SCHEMA_VERSION, **_payload(store)}
            )
        )

    # Hangs on the store, not the client: survives an entry reload.
    connection.subscriptions[msg_id] = store.async_subscribe(_push)
    _send_versioned(connection, msg_id, {})
    _push()


async def _list(connection: Any, msg: dict, client: Any, store: FavoritesStore):
    _send_versioned(connection, msg["id"], _payload(store))


async def _add(connection: Any, msg: dict, client: Any, store: FavoritesStore):
    source = validate_source(client, msg["source"])
    fav = await store.async_add(source, build_snapshot(client, source))
    _send_versioned(connection, msg["id"], {"favorite": fav, "revision": store.revision})


async def _remove(connection: Any, msg: dict, client: Any, store: FavoritesStore):
    await store.async_remove(msg["favorite_id"])
    _send_versioned(connection, msg["id"], {"revision": store.revision})


async def _reorder(connection: Any, msg: dict, client: Any, store: FavoritesStore):
    await store.async_reorder(msg["favorite_ids"], msg["revision"])
    _send_versioned(connection, msg["id"], _payload(store))


async def _label(connection: Any, msg: dict, client: Any, store: FavoritesStore):
    # No revision check: the last save wins (per favorite, harmless).
    fav = await store.async_set_label(msg["favorite_id"], msg["name"], msg["caption"])
    _send_versioned(connection, msg["id"], {"favorite": fav, "revision": store.revision})


async def _refresh_snapshot(
    connection: Any, msg: dict, client: Any, store: FavoritesStore
):
    fav_id = msg["favorite_id"]
    current = next((f for f in store.list(SCOPE_ALL) if f["id"] == fav_id), None)
    if current is None:
        raise FavoriteNotFoundError(fav_id)
    snapshot = build_snapshot(client, current["source"])
    if snapshot is None:
        # Never replace a stored snapshot with "nothing" (machine off or
        # recipes not read yet).
        raise NotCachedError("recipe is not in the cache")
    fav = await store.async_set_snapshot(fav_id, snapshot)
    _send_versioned(connection, msg["id"], {"favorite": fav, "revision": store.revision})


async def _brew(connection: Any, msg: dict, client: Any, store: FavoritesStore):
    """Brew a favorite from its stored source.

    The active profile of the client is never switched: a DirectKey favorite
    only picks the recipe ID of its own profile. No automatic retry: a brew
    command that failed may have reached the machine.
    """
    fav_id = msg["favorite_id"]
    current = next((f for f in store.list(SCOPE_ALL) if f["id"] == fav_id), None)
    if current is None:
        raise FavoriteNotFoundError(fav_id)
    # The machine type or brand may have changed since the favorite was added.
    source = validate_source(client, current["source"])
    two_cups = msg.get("two_cups", False)
    try:
        if source["kind"] == "directkey":
            brewed = await client.brew_directkey(
                DirectKeyCategory[source["category"].upper()],
                two_cups=two_cups,
                profile=source["profile"],
            )
        else:
            brewed = await client.brew_recipe(
                RecipeId(200 + source["recipe_type"]), two_cups=two_cups
            )
    except ValueError as exc:
        _LOGGER.warning("Favorite %s failed brew-time validation: %s", fav_id, exc)
        connection.send_error(msg["id"], "brew_failed", str(exc))
        return
    except Exception:  # noqa: BLE001 - Bluetooth errors, timeouts
        _LOGGER.exception("Failed to brew favorite %s", fav_id)
        connection.send_error(
            msg["id"], "brew_failed", "Brewing favorite failed; see HA logs"
        )
        return
    if not brewed:
        connection.send_error(
            msg["id"],
            "brew_failed",
            "The machine refused to start brewing (busy, not ready, or "
            "disconnected). Check the machine and try again.",
        )
        return
    _send_versioned(connection, msg["id"], {"brewed": True})


_COMMANDS = (
    ("subscribe", {}, _subscribe),
    ("list", {}, _list),
    ("add", {vol.Required("source"): dict}, _add),
    ("remove", {vol.Required("favorite_id"): cv.string}, _remove),
    (
        "reorder",
        {
            vol.Required("favorite_ids"): [cv.string],
            vol.Required("revision"): cv.string,
        },
        _reorder,
    ),
    ("refresh_snapshot", {vol.Required("favorite_id"): cv.string}, _refresh_snapshot),
    (
        "label",
        {
            vol.Required("favorite_id"): cv.string,
            vol.Required("name"): vol.Any(None, str),
            vol.Required("caption"): vol.Any(None, str),
        },
        _label,
    ),
    (
        "brew",
        {
            vol.Required("favorite_id"): cv.string,
            vol.Optional("two_cups", default=False): bool,
        },
        _brew,
    ),
)

# Handlers kept by name for direct calls (tests, later tasks).
HANDLERS: dict[str, Any] = {}


def _build(name: str, schema: dict, func: Callable[..., Awaitable[None]]):
    guarded = _guarded(func)

    @websocket_api.websocket_command(
        {
            vol.Required("type"): f"melitta_barista/favorites/{name}",
            vol.Required("entry_id"): cv.string,
            **schema,
        }
    )
    @websocket_api.async_response
    async def handler(hass: HomeAssistant, connection: Any, msg: dict) -> None:
        await guarded(hass, connection, msg)

    handler.__name__ = f"ws_favorites_{name}"
    return handler


for _name, _schema, _func in _COMMANDS:
    HANDLERS[_name] = _build(_name, _schema, _func)


@callback
def async_register_favorites_websocket(hass: HomeAssistant) -> None:
    """Register the favorites commands once per Home Assistant instance."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get(_FLAG):
        return
    for handler in HANDLERS.values():
        websocket_api.async_register_command(hass, handler)
    domain_data[_FLAG] = True
