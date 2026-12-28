"""WebSocket commands for the per-machine favorites list.

Rights: none of these commands is ``require_admin``. Favorites are one
shared list per machine for everyday use, so access follows the entity
permissions of that machine: reading needs read access, editing and
brewing need control access. The ``entry_id`` alone grants nothing. This
differs from the sommelier favorites, which are admin-only because they
belong to the AI recipe database.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import voluptuous as vol
from homeassistant.auth.permissions.const import POLICY_CONTROL, POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN, DirectKeyCategory, RecipeId
from .favorites import (
    MAX_FAVORITES,
    DuplicateFavoriteError,
    FavoriteNotFoundError,
    FavoritesFullError,
    FavoritesStore,
    InvalidLabelError,
    NotCachedError,
    ReorderMismatchError,
    SourceUnavailableError,
    StaleRevisionError,
    UnsupportedSourceError,
    async_get_favorites_store,
    build_snapshot,
    model_pending,
    source_available,
    supports_favorites,
    validate_source,
)
from .nivona_brew import collect_overrides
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
    (StaleRevisionError, "stale_revision"),
    (InvalidLabelError, "invalid_label"),
    (NotCachedError, "not_cached"),
    (SourceUnavailableError, "source_unavailable"),
    (UnsupportedSourceError, "unsupported"),
)

_BREW_UNCONFIRMED = "Brew start was not confirmed. Check the machine before trying again."

_Handler = Callable[[HomeAssistant, Any, dict], Awaitable[None]]


def _may_access(hass: HomeAssistant, user: Any, entry_id: str, policy: str) -> bool:
    """Return whether the user has ``policy`` on every entity of the machine.

    Requiring all enabled entities means a favorite never allows more than
    the user could do with the machine's own entities. No entities, no access.
    """
    if user.is_admin:
        return True
    entity_ids = [
        ent.entity_id
        for ent in er.async_entries_for_config_entry(er.async_get(hass), entry_id)
        if ent.disabled_by is None
    ]
    return bool(entity_ids) and all(
        user.permissions.check_entity(entity_id, policy) for entity_id in entity_ids
    )


def _view(client: Any, fav: dict) -> dict:
    """Return a favorite as sent to clients, with its live availability."""
    source = fav["source"]
    view = {**fav, "available": source_available(client, source)}
    if view["available"] and source["kind"] == "mycoffee":
        view["current_name"] = client.my_coffee_names.get(source["slot"])
    return view


def _stored(store: FavoritesStore, client: Any, fav_id: str) -> dict:
    """Return a stored favorite whose source still exists on the machine."""
    fav = next((f for f in store.list() if f["id"] == fav_id), None)
    if fav is None:
        raise FavoriteNotFoundError(fav_id)
    # The machine type may have changed since the favorite was added.
    if not source_available(client, fav["source"]):
        raise SourceUnavailableError("the source no longer exists on this machine")
    return fav


def _payload(store: FavoritesStore, client: Any) -> dict[str, Any]:
    """Return the complete list as sent by ``list``, ``reorder`` and events."""
    return {
        "favorites": [_view(client, f) for f in store.list()],
        "revision": store.revision,
        "max": MAX_FAVORITES,
    }


def _guarded(func: Callable[..., Awaitable[None]], policy: str) -> _Handler:
    """Check access, resolve client + store, gate on support, map store errors.

    The wrapped function receives ``(hass, connection, msg, client, store)``.
    """

    @functools.wraps(func)
    async def wrapper(hass: HomeAssistant, connection: Any, msg: dict) -> None:
        if not _may_access(hass, connection.user, msg["entry_id"], policy):
            # Same answer for unknown entries, so IDs cannot be probed.
            connection.send_error(
                msg["id"], websocket_api.ERR_UNAUTHORIZED, "Unauthorized"
            )
            return
        client, err = _resolve_brew_client(hass, msg)
        if err is not None:
            connection.send_error(msg["id"], *err)
            return
        if model_pending(client):
            # Clients retry this one; "unsupported" is final for them.
            connection.send_error(
                msg["id"], "client_not_ready", "The machine model is not known yet"
            )
            return
        if not supports_favorites(client):
            connection.send_error(
                msg["id"], "unsupported", "Favorites are not supported on this machine"
            )
            return
        try:
            store = await async_get_favorites_store(hass, msg["entry_id"])
            await func(hass, connection, msg, client, store)
        except HomeAssistantError as exc:
            for exc_type, code in _ERROR_CODES:
                if isinstance(exc, exc_type):
                    connection.send_error(msg["id"], code, str(exc))
                    return
            raise

    return wrapper


async def _subscribe(
    hass: HomeAssistant, connection: Any, msg: dict, client: Any, store: FavoritesStore
) -> None:
    msg_id = msg["id"]

    @callback
    def _push() -> None:
        # Permissions can change while the subscription is open.
        if not _may_access(hass, connection.user, msg["entry_id"], POLICY_READ):
            return
        # A reload replaces the client; without one keep the last known.
        current, _err = _resolve_brew_client(hass, msg)
        connection.send_message(
            websocket_api.event_message(
                msg_id,
                {"schema_version": SCHEMA_VERSION, **_payload(store, current or client)},
            )
        )

    # Hangs on the store, not the client: survives an entry reload.
    connection.subscriptions[msg_id] = store.async_subscribe(_push)
    _send_versioned(connection, msg_id, {})
    _push()


async def _list(
    hass: HomeAssistant, connection: Any, msg: dict, client: Any, store: FavoritesStore
) -> None:
    _send_versioned(connection, msg["id"], _payload(store, client))


def _send_favorite(
    connection: Any, msg_id: int, client: Any, store: FavoritesStore, fav: dict
) -> None:
    _send_versioned(
        connection, msg_id, {"favorite": _view(client, fav), "revision": store.revision}
    )


async def _add(
    hass: HomeAssistant, connection: Any, msg: dict, client: Any, store: FavoritesStore
) -> None:
    source = validate_source(client, msg["source"])
    fav = await store.async_add(source, build_snapshot(client, source))
    _send_favorite(connection, msg["id"], client, store, fav)


async def _remove(
    hass: HomeAssistant, connection: Any, msg: dict, client: Any, store: FavoritesStore
) -> None:
    await store.async_remove(msg["favorite_id"])
    _send_versioned(connection, msg["id"], {"revision": store.revision})


async def _reorder(
    hass: HomeAssistant, connection: Any, msg: dict, client: Any, store: FavoritesStore
) -> None:
    await store.async_reorder(msg["favorite_ids"], msg["revision"])
    _send_versioned(connection, msg["id"], _payload(store, client))


async def _label(
    hass: HomeAssistant, connection: Any, msg: dict, client: Any, store: FavoritesStore
) -> None:
    fav = await store.async_set_label(
        msg["favorite_id"], msg["name"], msg["caption"], msg["revision"]
    )
    _send_favorite(connection, msg["id"], client, store, fav)


async def _refresh_snapshot(
    hass: HomeAssistant, connection: Any, msg: dict, client: Any, store: FavoritesStore
) -> None:
    fav_id = msg["favorite_id"]
    snapshot = build_snapshot(client, _stored(store, client, fav_id)["source"])
    if snapshot is None:
        # Never replace a stored snapshot with "nothing" (machine off or
        # recipes not read yet).
        raise NotCachedError("recipe is not in the cache")
    fav = await store.async_set_snapshot(fav_id, snapshot)
    _send_favorite(connection, msg["id"], client, store, fav)


async def _brew(
    hass: HomeAssistant, connection: Any, msg: dict, client: Any, store: FavoritesStore
) -> None:
    """Brew a favorite from its stored source.

    The active profile of the client is never switched: a DirectKey favorite
    only picks the recipe ID of its own profile. No automatic retry: a brew
    command that failed may have reached the machine.
    """
    fav_id = msg["favorite_id"]
    source = _stored(store, client, fav_id)["source"]
    two_cups = msg.get("two_cups", False)
    try:
        if source["kind"] in ("catalog", "mycoffee") and two_cups:
            raise ValueError("This source does not support a double-brew flag")
        if source["kind"] == "catalog":
            selector = source["recipe_id"]
            overrides = collect_overrides(hass, client, er.async_get(hass), selector)
            brewed = await client.brew_nivona(selector, overrides or None)
        elif source["kind"] == "mycoffee":
            brewed = await client.brew_mycoffee_slot(source["slot"])
        elif source["kind"] == "directkey":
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
            msg["id"], "brew_failed", _BREW_UNCONFIRMED
        )
        return
    if not brewed:
        connection.send_error(
            msg["id"],
            "brew_failed",
            _BREW_UNCONFIRMED,
        )
        return
    _send_versioned(connection, msg["id"], {"brewed": True})


_COMMANDS = (
    ("subscribe", {}, _subscribe),
    ("list", {}, _list),
    # Any value passes here: ``validate_source`` answers ``unsupported``.
    ("add", {vol.Required("source"): object}, _add),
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
            vol.Required("revision"): cv.string,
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

# Everything else changes the shared list or operates the machine.
_READ_COMMANDS = frozenset({"subscribe", "list"})

# Handlers kept by name for direct calls (tests, later tasks).
HANDLERS: dict[str, Any] = {}


def _build(name: str, schema: dict, func: Callable[..., Awaitable[None]]) -> _Handler:
    policy = POLICY_READ if name in _READ_COMMANDS else POLICY_CONTROL
    guarded = _guarded(func, policy)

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
