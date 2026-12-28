"""Brewing a favorite: client profile override and websocket command."""

from __future__ import annotations

import asyncio
import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from bleak.exc import BleakError
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.melitta_barista import favorites_api as fa
from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.const import (
    DOMAIN,
    DirectKeyCategory,
    MachineType,
    MachineProcess,
    RecipeId,
    get_directkey_id,
)
from custom_components.melitta_barista.protocol import (
    MachineRecipe,
    MachineStatus,
    RecipeComponent,
)


# -- client: brew_directkey(profile=...) ------------------------------------


def _ble_client(mock_bleak_client) -> MelittaBleClient:
    client = MelittaBleClient("AA:BB:CC:DD:EE:FF")
    client._connected = True
    client._client = mock_bleak_client
    client._protocol = MagicMock()
    client._protocol.read_status = AsyncMock(return_value=None)
    client._status = MachineStatus(process=MachineProcess.READY)
    recipe = MachineRecipe(
        recipe_id=302, recipe_type=0,
        component1=RecipeComponent(), component2=RecipeComponent(),
    )
    client._protocol.read_recipe = AsyncMock(return_value=recipe)
    client._protocol.write_recipe = AsyncMock(return_value=True)
    client._protocol.write_alphanumeric = AsyncMock(return_value=True)
    client._protocol.start_process = AsyncMock(return_value=True)
    return client


async def test_profile_override_reads_that_profiles_recipe(mock_bleak_client):
    client = _ble_client(mock_bleak_client)
    client.active_profile = 0
    client._profile_names = {0: "Zero", 1: "One"}
    intent = MagicMock()
    client._record_brew_intent = intent

    assert await client.brew_directkey(
        DirectKeyCategory.CAPPUCCINO, two_cups=True, profile=1
    )

    expected = get_directkey_id(1, DirectKeyCategory.CAPPUCCINO)
    assert expected != get_directkey_id(0, DirectKeyCategory.CAPPUCCINO)
    assert client._protocol.read_recipe.await_args.args[1] == expected
    assert client.active_profile == 0
    kwargs = intent.call_args.kwargs
    assert kwargs["profile"] == 1
    assert kwargs["profile_name"] == "One"
    assert kwargs["two_cups"] is True


async def test_without_profile_uses_active_profile(mock_bleak_client):
    client = _ble_client(mock_bleak_client)
    client.active_profile = 2
    assert await client.brew_directkey(DirectKeyCategory.ESPRESSO)
    expected = get_directkey_id(2, DirectKeyCategory.ESPRESSO)
    assert client._protocol.read_recipe.await_args.args[1] == expected
    assert client.active_profile == 2


# -- websocket ---------------------------------------------------------------


def _client(ext=("HC", "HJ")):
    return SimpleNamespace(
        brand=SimpleNamespace(supported_extensions=frozenset(ext)),
        machine_type=MachineType.BARISTA_TS,
        directkey_recipes={},
        base_recipes={},
        active_profile=0,
        brew_directkey=AsyncMock(return_value=True),
        brew_recipe=AsyncMock(return_value=True),
    )


async def _setup(hass, source, client=None):
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    entry.runtime_data = client if client is not None else _client()
    er.async_get(hass).async_get_or_create(
        "sensor", DOMAIN, f"{entry.entry_id}_state", config_entry=entry
    )
    store = await fa.async_get_favorites_store(hass, entry.entry_id)
    fav = await store.async_add(source, None)
    return entry, fav


def _conn(is_admin=False):
    conn = MagicMock()
    conn.user.is_admin = is_admin
    conn.subscriptions = {}
    return conn


async def _brew(hass, entry, fav_id, conn, **extra):
    handler = inspect.unwrap(fa.HANDLERS["brew"])
    await handler(
        hass, conn,
        {"id": 1, "entry_id": entry.entry_id, "favorite_id": fav_id, **extra},
    )


def _code(conn):
    return conn.send_error.call_args.args[1]


DK = {"kind": "directkey", "profile": 1, "category": "cappuccino"}


async def test_directkey_favorite_brews_with_profile(hass, hass_storage):
    entry, fav = await _setup(hass, DK)
    conn = _conn(is_admin=False)  # non-admin may brew
    await _brew(hass, entry, fav["id"], conn, two_cups=True)
    entry.runtime_data.brew_directkey.assert_awaited_once_with(
        DirectKeyCategory.CAPPUCCINO, two_cups=True, profile=1
    )
    entry.runtime_data.brew_recipe.assert_not_called()
    conn.send_error.assert_not_called()
    assert conn.send_result.call_args.args[1]["brewed"] is True
    assert entry.runtime_data.active_profile == 0


async def test_recipe_favorite_brews_recipe_id(hass, hass_storage):
    entry, fav = await _setup(hass, {"kind": "recipe", "recipe_type": 16})
    conn = _conn()
    await _brew(hass, entry, fav["id"], conn)
    entry.runtime_data.brew_recipe.assert_awaited_once_with(
        RecipeId(216), two_cups=False
    )
    entry.runtime_data.brew_directkey.assert_not_called()
    assert conn.send_result.call_args.args[1]["brewed"] is True


async def test_false_result_is_brew_failed_without_retry(hass, hass_storage):
    entry, fav = await _setup(hass, DK)
    entry.runtime_data.brew_directkey.return_value = False
    conn = _conn()
    await _brew(hass, entry, fav["id"], conn)
    assert _code(conn) == "brew_failed"
    assert "not confirmed" in conn.send_error.call_args.args[2]
    assert entry.runtime_data.brew_directkey.await_count == 1


async def test_exceptions_are_brew_failed_without_retry(hass, hass_storage):
    for exc in (BleakError("gone"), asyncio.TimeoutError(), ValueError("bad")):
        entry, fav = await _setup(hass, DK)
        entry.runtime_data.brew_directkey.side_effect = exc
        conn = _conn()
        await _brew(hass, entry, fav["id"], conn)
        assert _code(conn) == "brew_failed"
        assert entry.runtime_data.brew_directkey.await_count == 1
        conn.send_result.assert_not_called()


async def test_unknown_favorite_is_not_found(hass, hass_storage):
    entry, _ = await _setup(hass, DK)
    conn = _conn()
    await _brew(hass, entry, "nope", conn)
    assert _code(conn) == "not_found"
    entry.runtime_data.brew_directkey.assert_not_called()


async def test_stored_source_that_no_longer_exists_is_unavailable(
    hass, hass_storage
):
    # recipe_type 16 is valid for a barista TS; a stored, now invalid type is not
    entry, fav = await _setup(hass, {"kind": "recipe", "recipe_type": 9999})
    conn = _conn()
    await _brew(hass, entry, fav["id"], conn)
    assert _code(conn) == "source_unavailable"
    entry.runtime_data.brew_recipe.assert_not_called()


async def test_changed_composition_brews_the_current_source(hass, hass_storage):
    entry, fav = await _setup(hass, DK)
    store = await fa.async_get_favorites_store(hass, entry.entry_id)
    await store.async_set_snapshot(fav["id"], {"name": "old composition"})
    conn = _conn()
    await _brew(hass, entry, fav["id"], conn)
    entry.runtime_data.brew_directkey.assert_awaited_once_with(
        DirectKeyCategory.CAPPUCCINO, two_cups=False, profile=1
    )
    # Brewing never refreshes the snapshot; that stays an explicit action.
    assert store.list()[0]["snapshot"] == {"name": "old composition"}


async def test_brew_targets_the_machine_of_the_entry(hass, hass_storage):
    first, fav = await _setup(hass, DK)
    second, _ = await _setup(hass, DK)
    await _brew(hass, first, fav["id"], _conn())
    first.runtime_data.brew_directkey.assert_awaited_once()
    second.runtime_data.brew_directkey.assert_not_called()
    conn = _conn()
    await _brew(hass, second, fav["id"], conn)
    assert _code(conn) == "not_found"
    second.runtime_data.brew_directkey.assert_not_called()


async def test_brew_read_reaches_favorite_snapshot_and_entity_listeners(hass, hass_storage):
    """A fresh brew read supersedes stale cached data for both source types."""
    for source in (DK, {"kind": "recipe", "recipe_type": 0}):
        client = _ble_client(MagicMock(is_connected=True))
        client._machine_type = MachineType.BARISTA_TS
        client._record_brew_intent = MagicMock()
        category = DirectKeyCategory.CAPPUCCINO
        direct = source["kind"] == "directkey"
        slot = get_directkey_id(1, category) if direct else 200

        def recipe(portion):
            return MachineRecipe(
                recipe_id=slot, recipe_type=0,
                component1=RecipeComponent(process=1, portion=portion),
                component2=RecipeComponent(),
            )

        if direct:
            client.directkey_recipes[1] = {category: recipe(8)}
        else:
            client.base_recipes[slot] = recipe(8)
        client._protocol.read_recipe.return_value = recipe(24)
        updates = MagicMock()
        client.add_recipe_refresh_callback(updates)
        entry, fav = await _setup(hass, source, client)
        conn = _conn(is_admin=True)
        await _brew(hass, entry, fav["id"], conn)
        conn.send_error.assert_not_called()
        assert client._protocol.write_recipe.await_args.args[3].portion_ml == 120
        await inspect.unwrap(fa.HANDLERS["refresh_snapshot"])(
            hass, conn, {"id": 2, "entry_id": entry.entry_id, "favorite_id": fav["id"]}
        )
        saved = conn.send_result.call_args.args[1]["favorite"]["snapshot"]
        assert saved["c1"]["portion_ml"] == 120
        updates.assert_called_once_with(slot, client._protocol.read_recipe.return_value)
        client._protocol.read_recipe.assert_awaited_once()
        assert client.active_profile == 0
