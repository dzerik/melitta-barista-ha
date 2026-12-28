"""Tests for the per-machine favorites store."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from custom_components.melitta_barista.const import (
    DOMAIN,
    DirectKeyCategory,
    MachineType,
)
from custom_components.melitta_barista.favorites import (
    DIRECTKEY_TOKENS,
    MAX_FAVORITES,
    DuplicateFavoriteError,
    FavoriteNotFoundError,
    FavoritesFullError,
    FavoritesStore,
    InvalidLabelError,
    ReorderMismatchError,
    StaleRevisionError,
    UnsupportedSourceError,
    async_get_favorites_store,
    async_remove_favorites_store,
    build_snapshot,
    supports_favorites,
    validate_source,
)
from custom_components.melitta_barista.const import ComponentProcess
from custom_components.melitta_barista.protocol import MachineRecipe, RecipeComponent


def _client(ext=("HC", "HJ"), machine_type=MachineType.BARISTA_TS, **kw):
    return SimpleNamespace(
        brand=SimpleNamespace(supported_extensions=frozenset(ext)),
        machine_type=machine_type,
        directkey_recipes=kw.get("directkey_recipes", {}),
        base_recipes=kw.get("base_recipes", {}),
    )


def _src(n: int) -> dict:
    return {"kind": "recipe", "recipe_type": n}


async def _store(hass, entry_id="e1") -> FavoritesStore:
    store = FavoritesStore(hass, entry_id)
    await store.async_load()
    return store


async def test_add_list_persist(hass, hass_storage):
    store = await _store(hass)
    a = await store.async_add(_src(1), None)
    b = await store.async_add(_src(2), {"name": "x"})
    assert [f["id"] for f in store.list()] == [a["id"], b["id"]]
    assert a["created"]
    again = await _store(hass)
    assert [f["id"] for f in again.list()] == [a["id"], b["id"]]
    assert again.list()[1]["snapshot"] == {"name": "x"}


async def test_loads_a_list_saved_by_an_earlier_version(hass, hass_storage):
    """The stored layout is fixed data here, not written by the current code."""
    saved = {
        "id": "f1",
        "source": _src(1),
        "snapshot": None,
        "created": "2026-12-26T10:00:00+00:00",
        "name": "Mine",
    }
    key = f"{DOMAIN}.favorites.e1"
    hass_storage[key] = {
        "version": 1,
        "minor_version": 1,
        "key": key,
        "data": {"scopes": {"all": [saved]}},
    }
    assert (await _store(hass)).list() == [saved]


async def test_ninth_rejected(hass, hass_storage):
    store = await _store(hass)
    for i in range(MAX_FAVORITES):
        await store.async_add(_src(i), None)
    with pytest.raises(FavoritesFullError):
        await store.async_add(_src(99), None)
    assert len(store.list()) == MAX_FAVORITES


async def test_duplicate_rejected(hass, hass_storage):
    store = await _store(hass)
    await store.async_add(_src(1), None)
    with pytest.raises(DuplicateFavoriteError):
        await store.async_add(_src(1), None)


async def test_remove_unknown(hass, hass_storage):
    store = await _store(hass)
    fav = await store.async_add(_src(1), None)
    with pytest.raises(FavoriteNotFoundError):
        await store.async_remove("nope")
    await store.async_remove(fav["id"])
    assert store.list() == []


async def test_reorder_requires_current_revision(hass, hass_storage):
    store = await _store(hass)
    a = await store.async_add(_src(1), None)
    b = await store.async_add(_src(2), None)
    stale = store.revision
    result = await store.async_reorder([b["id"], a["id"]], stale)
    assert [f["id"] for f in result] == [b["id"], a["id"]]
    assert store.revision != stale
    with pytest.raises(ReorderMismatchError):
        await store.async_reorder([a["id"], b["id"]], stale)
    assert [f["id"] for f in store.list()] == [b["id"], a["id"]]
    rev = store.revision
    for bad in ([a["id"]], [a["id"], "x"], [a["id"], a["id"]], [a["id"], b["id"], "y"]):
        with pytest.raises(ReorderMismatchError):
            await store.async_reorder(bad, rev)
    assert [f["id"] for f in store.list()] == [b["id"], a["id"]]


async def test_concurrent_adds_respect_limit(hass, hass_storage):
    store = await _store(hass)
    for i in range(MAX_FAVORITES - 1):
        await store.async_add(_src(i), None)
    results = await asyncio.gather(
        store.async_add(_src(50), None),
        store.async_add(_src(51), None),
        return_exceptions=True,
    )
    assert sum(isinstance(r, dict) for r in results) == 1
    assert sum(isinstance(r, FavoritesFullError) for r in results) == 1
    assert len(store.list()) == MAX_FAVORITES


async def test_listener_called(hass, hass_storage):
    store = await _store(hass)
    calls = []
    unsub = store.async_subscribe(lambda: calls.append(1))
    a = await store.async_add(_src(1), None)
    b = await store.async_add(_src(2), None)
    assert len(calls) == 2
    await store.async_reorder([b["id"], a["id"]], store.revision)
    assert len(calls) == 3
    await store.async_set_snapshot(a["id"], {"name": "n"})
    assert len(calls) == 4
    await store.async_remove(a["id"])
    assert len(calls) == 5
    unsub()
    await store.async_remove(b["id"])
    assert len(calls) == 5


async def test_store_survives_reload(hass, hass_storage):
    first = await async_get_favorites_store(hass, "e2")
    assert await async_get_favorites_store(hass, "e2") is first
    await first.async_add(_src(1), None)
    key = f"{DOMAIN}.favorites.e2"
    assert key in hass_storage
    await async_remove_favorites_store(hass, "e2")
    assert key not in hass_storage
    assert "e2" not in hass.data[DOMAIN]["favorites"]


def test_directkey_tokens():
    assert DIRECTKEY_TOKENS == (
        "espresso", "cafe_creme", "cappuccino", "latte_macchiato",
        "milk_froth", "milk", "water",
    )


def test_build_snapshot_directkey():
    client = _client(
        directkey_recipes={1: {DirectKeyCategory.CAPPUCCINO: MachineRecipe(
            recipe_type=16,
            component1=RecipeComponent(process=ComponentProcess.COFFEE),
        )}}
    )
    snap = build_snapshot(
        client, {"kind": "directkey", "profile": 1, "category": "cappuccino"}
    )
    assert snap["name"] == "Café au Lait"
    assert snap["recipe_type"] == 16
    assert snap["c1"]["process"] == "coffee"
    assert set(snap["c2"]) == set(snap["c1"])


async def test_build_snapshot_missing_cache(hass, hass_storage):
    client = _client()
    source = {"kind": "directkey", "profile": 1, "category": "espresso"}
    assert build_snapshot(client, source) is None
    assert build_snapshot(client, _src(1)) is None
    store = await _store(hass)
    fav = await store.async_add(source, None)
    assert store.list() == [fav]


def test_validate_source_rejects():
    ts = _client()
    ok = {"kind": "directkey", "profile": 0, "category": "milk"}
    assert validate_source(ts, ok) == ok
    for bad in (
        {"kind": "directkey", "profile": 1, "category": "mocha"},
        {"kind": "directkey", "profile": 9, "category": "milk"},
        {"kind": "recipe", "recipe_type": 24},
        {"kind": "other"},
    ):
        with pytest.raises(UnsupportedSourceError):
            validate_source(ts, bad)
    with pytest.raises(UnsupportedSourceError):
        validate_source(_client(ext=("HU",)), ok)
    t = _client(machine_type=MachineType.BARISTA_T)
    with pytest.raises(UnsupportedSourceError):
        validate_source(t, _src(10))
    assert validate_source(t, _src(16)) == _src(16)


async def test_set_label_name_and_caption(hass, hass_storage):
    store = await _store(hass)
    a = await store.async_add(_src(1), None)
    fav = await store.async_set_label(a["id"], "  Mein Kaffee ", " Julia ", store.revision)
    assert fav["name"] == "Mein Kaffee"
    assert fav["caption"] == "Julia"
    assert store.list()[0]["name"] == "Mein Kaffee"


async def test_set_label_empty_and_null(hass, hass_storage):
    store = await _store(hass)
    a = await store.async_add(_src(1), None)
    await store.async_set_label(a["id"], "X", "Y", store.revision)
    fav = await store.async_set_label(a["id"], "   ", "", store.revision)
    assert "name" not in fav
    assert fav["caption"] == ""
    fav = await store.async_set_label(a["id"], "X", None, store.revision)
    assert fav["name"] == "X"
    assert "caption" not in fav
    fav = await store.async_set_label(a["id"], None, None, store.revision)
    assert "name" not in fav
    assert "caption" not in fav
    fav = await store.async_set_label(a["id"], None, "  ", store.revision)
    assert fav["caption"] == ""


async def test_set_label_length_limit(hass, hass_storage):
    store = await _store(hass)
    a = await store.async_add(_src(1), None)
    await store.async_set_label(a["id"], "n" * 40, "c" * 40, store.revision)
    rev = store.revision
    with pytest.raises(InvalidLabelError):
        await store.async_set_label(a["id"], "n" * 41, None, store.revision)
    with pytest.raises(InvalidLabelError):
        await store.async_set_label(a["id"], None, "c" * 41, store.revision)
    with pytest.raises(InvalidLabelError):
        await store.async_set_label(a["id"], " " + "n" * 41 + " ", None, store.revision)
    assert store.revision == rev
    assert store.list()[0]["name"] == "n" * 40
    assert store.list()[0]["caption"] == "c" * 40
    await store.async_set_label(a["id"], " " + "n" * 40 + " ", None, store.revision)


async def test_set_label_unknown_id(hass, hass_storage):
    store = await _store(hass)
    with pytest.raises(FavoriteNotFoundError):
        await store.async_set_label("nope", "x", None, store.revision)


async def test_label_survives_reorder_snapshot_and_reload(hass, hass_storage):
    store = await _store(hass)
    a = await store.async_add(_src(1), None)
    b = await store.async_add(_src(2), None)
    await store.async_set_label(a["id"], "Name", "", store.revision)
    await store.async_reorder([b["id"], a["id"]], store.revision)
    await store.async_set_snapshot(a["id"], {"name": "s"})
    again = await _store(hass)
    fav = next(f for f in again.list() if f["id"] == a["id"])
    assert fav["name"] == "Name"
    assert fav["caption"] == ""
    assert fav["snapshot"] == {"name": "s"}


async def test_set_label_stale_revision(hass, hass_storage):
    store = await _store(hass)
    a = await store.async_add(_src(1), None)
    stale = store.revision
    await store.async_add(_src(2), None)
    with pytest.raises(StaleRevisionError):
        await store.async_set_label(a["id"], "x", None, stale)
    assert "name" not in store.list()[0]


def test_supports_favorites_needs_a_recognized_model():
    assert supports_favorites(_client())
    assert supports_favorites(_client(machine_type=MachineType.BARISTA_T))
    assert not supports_favorites(_client(machine_type=None))
    assert not supports_favorites(_client(ext=()))


def test_profile_limit_follows_the_model():
    def source(profile):
        return {"kind": "directkey", "profile": profile, "category": "milk"}

    ts, t = _client(), _client(machine_type=MachineType.BARISTA_T)
    assert validate_source(ts, source(8)) == source(8)
    assert validate_source(t, source(4)) == source(4)
    for client, profile in ((ts, 9), (t, 5)):
        with pytest.raises(UnsupportedSourceError):
            validate_source(client, source(profile))


async def test_removal_waits_for_writes_and_rejects_stale_handles(hass, monkeypatch):
    """An outstanding save must never restore data after entry removal."""
    store = await async_get_favorites_store(hass, "removing")
    await store.async_add(_src(0), None)
    started, release = asyncio.Event(), asyncio.Event()
    save = store._store.async_save

    async def delayed(data):
        started.set()
        await release.wait()
        await save(data)

    monkeypatch.setattr(store._store, "async_save", delayed)
    add = asyncio.create_task(store.async_add(_src(1), None))
    await asyncio.wait_for(started.wait(), 2)
    remove = asyncio.create_task(async_remove_favorites_store(hass, "removing"))
    try:
        # Give removal a chance to finish if it incorrectly bypasses the save.
        await asyncio.wait({remove}, timeout=0.1)
    finally:
        release.set()
        await asyncio.gather(add, remove)
    fresh = await async_get_favorites_store(hass, "removing")
    assert fresh.list() == []
    with pytest.raises(FavoriteNotFoundError):
        await store.async_add(_src(2), None)
    assert store.list() == []


async def test_simultaneous_first_access_shares_one_store(hass):
    """A slow storage read cannot split subscriptions across two instances."""
    stores = await asyncio.gather(
        *(async_get_favorites_store(hass, "initial") for _ in range(3))
    )
    assert all(store is stores[0] for store in stores)
