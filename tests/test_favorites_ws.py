"""Tests for the favorites websocket commands (handlers called directly)."""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from unittest.mock import MagicMock

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.melitta_barista import favorites_api as fa
from custom_components.melitta_barista.const import (
    DOMAIN,
    ComponentProcess,
    MachineType,
)
from custom_components.melitta_barista.protocol import (
    MachineRecipe,
    RecipeComponent,
)


def _client(ext=("HC", "HJ"), base_recipes=None):
    return SimpleNamespace(
        brand=SimpleNamespace(supported_extensions=frozenset(ext)),
        machine_type=MachineType.BARISTA_TS,
        directkey_recipes={},
        base_recipes=base_recipes if base_recipes is not None else {},
    )


def _recipe() -> MachineRecipe:
    comp = RecipeComponent(
        process=ComponentProcess.COFFEE, shots=1, blend=1, intensity=3,
        aroma=0, temperature=1, portion=8,
    )
    empty = RecipeComponent(
        process=ComponentProcess.NONE, shots=0, blend=1, intensity=2,
        aroma=0, temperature=1, portion=0,
    )
    return MachineRecipe(
        recipe_id=200, recipe_type=0, component1=comp, component2=empty
    )


def _entry(hass, client=None):
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    entry.runtime_data = client if client is not None else _client()
    return entry


def _conn(is_admin=False):
    conn = MagicMock()
    conn.user.is_admin = is_admin
    conn.subscriptions = {}
    return conn


def _run(name):
    return inspect.unwrap(fa.HANDLERS[name])


def _src(n=1):
    return {"kind": "recipe", "recipe_type": n}


def _events(conn):
    return [c.args[0] for c in conn.send_message.call_args_list]


def _error_code(conn):
    return conn.send_error.call_args.args[1]


async def test_non_admin_can_use_all_commands(hass, hass_storage):
    entry = _entry(hass)
    conn = _conn(is_admin=False)
    await _run("list")(hass, conn, {"id": 1, "entry_id": entry.entry_id})
    await _run("add")(
        hass, conn, {"id": 2, "entry_id": entry.entry_id, "source": _src(1)}
    )
    store = await fa.async_get_favorites_store(hass, entry.entry_id)
    await _run("reorder")(
        hass,
        conn,
        {
            "id": 3,
            "entry_id": entry.entry_id,
            "favorite_ids": [f["id"] for f in store.list()],
            "revision": store.revision,
        },
    )
    await _run("subscribe")(hass, conn, {"id": 4, "entry_id": entry.entry_id})
    conn.send_error.assert_not_called()
    assert conn.send_result.call_count == 4


async def test_subscribe_event_add_and_unsubscribe(hass, hass_storage):
    entry = _entry(hass)
    sub = _conn()
    other = _conn()
    await _run("subscribe")(hass, sub, {"id": 7, "entry_id": entry.entry_id})
    first = _events(sub)
    assert len(first) == 1
    assert first[0]["event"]["favorites"] == []
    assert first[0]["event"]["max"] == 8
    assert first[0]["event"]["schema_version"] == 1
    assert first[0]["id"] == 7
    await _run("add")(
        hass, other, {"id": 1, "entry_id": entry.entry_id, "source": _src(3)}
    )
    events = _events(sub)
    assert len(events) == 2
    assert events[1]["event"]["favorites"][0]["source"] == _src(3)
    sub.subscriptions[7]()
    await _run("add")(
        hass, other, {"id": 2, "entry_id": entry.entry_id, "source": _src(4)}
    )
    assert len(_events(sub)) == 2


async def test_subscription_survives_reload(hass, hass_storage):
    entry = _entry(hass)
    sub = _conn()
    await _run("subscribe")(hass, sub, {"id": 7, "entry_id": entry.entry_id})
    entry.runtime_data = _client()  # reload: brand-new client
    await _run("add")(
        hass, _conn(), {"id": 1, "entry_id": entry.entry_id, "source": _src(2)}
    )
    assert len(_events(sub)) == 2
    assert _events(sub)[1]["event"]["favorites"][0]["source"] == _src(2)


async def test_stale_reorder_is_invalid_order(hass, hass_storage):
    entry = _entry(hass)
    store = await fa.async_get_favorites_store(hass, entry.entry_id)
    a = await store.async_add(_src(1), None)
    b = await store.async_add(_src(2), None)
    stale = store.revision
    await store.async_remove(a["id"])
    await store.async_add(_src(1), None)
    sub = _conn()
    await _run("subscribe")(hass, sub, {"id": 1, "entry_id": entry.entry_id})
    before = store.list()
    conn = _conn()
    await _run("reorder")(
        hass,
        conn,
        {
            "id": 2,
            "entry_id": entry.entry_id,
            "favorite_ids": [f["id"] for f in reversed(before)],
            "revision": stale,
        },
    )
    assert _error_code(conn) == "invalid_order"
    assert store.list() == before
    assert len(_events(sub)) == 1
    assert store.list()[0]["id"] == b["id"]  # order untouched


async def test_add_empty_cache_then_refresh_snapshot(hass, hass_storage):
    client = _client()
    entry = _entry(hass, client)
    conn = _conn()
    await _run("add")(
        hass, conn, {"id": 1, "entry_id": entry.entry_id, "source": _src(0)}
    )
    fav = conn.send_result.call_args.args[1]["favorite"]
    assert fav["snapshot"] is None
    client.base_recipes[200] = _recipe()
    conn2 = _conn()
    await _run("refresh_snapshot")(
        hass,
        conn2,
        {"id": 2, "entry_id": entry.entry_id, "favorite_id": fav["id"]},
    )
    result = conn2.send_result.call_args.args[1]
    assert result["favorite"]["snapshot"]["recipe_type"] == 0
    assert result["revision"]


async def test_nivona_unsupported(hass, hass_storage):
    entry = _entry(hass, _client(ext=()))
    for name, extra in (
        ("list", {}),
        ("subscribe", {}),
        ("add", {"source": _src(1)}),
    ):
        conn = _conn()
        await _run(name)(
            hass, conn, {"id": 1, "entry_id": entry.entry_id, **extra}
        )
        assert _error_code(conn) == "unsupported", name


async def test_unknown_entry(hass, hass_storage):
    conn = _conn()
    await _run("list")(hass, conn, {"id": 1, "entry_id": "nope"})
    assert _error_code(conn) == "entry_not_found"


async def test_entry_without_client_is_no_device(hass, hass_storage):
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    entry.runtime_data = None
    conn = _conn()
    await _run("list")(hass, conn, {"id": 1, "entry_id": entry.entry_id})
    assert _error_code(conn) == "no_device"


async def test_error_code_mapping(hass, hass_storage):
    entry = _entry(hass)
    conn = _conn()
    await _run("remove")(
        hass, conn, {"id": 1, "entry_id": entry.entry_id, "favorite_id": "x"}
    )
    assert _error_code(conn) == "not_found"
    for n in range(7):
        await _run("add")(
            hass, _conn(),
            {"id": 2, "entry_id": entry.entry_id, "source": _src(n)},
        )
    dup = _conn()
    await _run("add")(
        hass, dup, {"id": 4, "entry_id": entry.entry_id, "source": _src(0)}
    )
    assert _error_code(dup) == "duplicate"
    await _run("add")(
        hass, _conn(), {"id": 2, "entry_id": entry.entry_id, "source": _src(7)}
    )
    full = _conn()
    await _run("add")(
        hass, full, {"id": 3, "entry_id": entry.entry_id, "source": _src(9)}
    )
    assert _error_code(full) == "favorites_full"
    bad = _conn()
    await _run("add")(
        hass, bad, {"id": 5, "entry_id": entry.entry_id, "source": {"kind": "x"}}
    )
    assert _error_code(bad) == "unsupported"


async def test_registration_idempotent(hass):
    fa.async_register_favorites_websocket(hass)
    fa.async_register_favorites_websocket(hass)
    assert hass.data[DOMAIN]["favorites_ws_registered"] is True


async def test_refresh_snapshot_empty_cache_keeps_snapshot(hass, hass_storage):
    client = _client(base_recipes={200: _recipe()})
    entry = _entry(hass, client)
    conn = _conn()
    await _run("add")(
        hass, conn, {"id": 1, "entry_id": entry.entry_id, "source": _src(0)}
    )
    fav = conn.send_result.call_args.args[1]["favorite"]
    assert fav["snapshot"] is not None
    store = await fa.async_get_favorites_store(hass, entry.entry_id)
    sub = _conn()
    await _run("subscribe")(hass, sub, {"id": 2, "entry_id": entry.entry_id})
    revision = store.revision
    client.base_recipes.clear()
    conn2 = _conn()
    await _run("refresh_snapshot")(
        hass, conn2,
        {"id": 3, "entry_id": entry.entry_id, "favorite_id": fav["id"]},
    )
    assert _error_code(conn2) == "not_cached"
    assert store.list()[0]["snapshot"] == fav["snapshot"]
    assert store.revision == revision
    assert len(_events(sub)) == 1


async def test_results_carry_schema_version(hass, hass_storage):
    entry = _entry(hass)
    conn = _conn()
    await _run("subscribe")(hass, conn, {"id": 1, "entry_id": entry.entry_id})
    assert conn.send_result.call_args.args[1] == {"schema_version": 1}
    conn = _conn()
    await _run("list")(hass, conn, {"id": 2, "entry_id": entry.entry_id})
    assert conn.send_result.call_args.args[1]["schema_version"] == 1


async def test_commands_registered_before_platforms(hass):
    """The card resubscribes as soon as the websocket is back after a
    restart; the commands must exist before the (slow) platform setup."""
    from unittest.mock import patch

    from homeassistant.config_entries import ConfigEntries

    from . import MOCK_CONFIG_DATA
    from .test_init import _mock_client

    entry = MockConfigEntry(
        domain=DOMAIN, data=MOCK_CONFIG_DATA, unique_id="aabbccddeeff"
    )
    entry.add_to_hass(hass)
    seen: list[bool] = []
    original = ConfigEntries.async_forward_entry_setups

    async def _forward(self, config_entry, platforms):
        seen.append(bool(hass.data[DOMAIN].get("favorites_ws_registered")))
        await original(self, config_entry, platforms)

    with (
        patch(
            "custom_components.melitta_barista.MelittaBleClient",
            return_value=_mock_client(),
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_ble_device_from_address",
            return_value=None,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_register_callback",
            return_value=lambda: None,
        ),
        patch.object(ConfigEntries, "async_forward_entry_setups", _forward),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert seen == [True]


async def _one_favorite(hass, entry):
    conn = _conn()
    await _run("add")(
        hass, conn, {"id": 1, "entry_id": entry.entry_id, "source": _src(1)}
    )
    store = await fa.async_get_favorites_store(hass, entry.entry_id)
    return store, store.list()[0]["id"]


async def test_label_sets_and_notifies_subscribers(hass, hass_storage):
    entry = _entry(hass)
    store, fav_id = await _one_favorite(hass, entry)
    sub = _conn()
    await _run("subscribe")(hass, sub, {"id": 7, "entry_id": entry.entry_id})
    conn = _conn(is_admin=False)
    await _run("label")(
        hass,
        conn,
        {
            "id": 2,
            "entry_id": entry.entry_id,
            "favorite_id": fav_id,
            "name": " Mein Kaffee ",
            "caption": "Henrike",
        },
    )
    conn.send_error.assert_not_called()
    result = conn.send_result.call_args.args[1]
    assert result["favorite"]["name"] == "Mein Kaffee"
    assert result["favorite"]["caption"] == "Henrike"
    events = _events(sub)
    assert events[-1]["event"]["favorites"][0]["name"] == "Mein Kaffee"
    assert events[-1]["event"]["favorites"][0]["caption"] == "Henrike"


async def test_label_null_removes_and_empty_caption_hides(hass, hass_storage):
    entry = _entry(hass)
    store, fav_id = await _one_favorite(hass, entry)
    base = {"entry_id": entry.entry_id, "favorite_id": fav_id}
    await _run("label")(
        hass, _conn(), {"id": 2, **base, "name": "A", "caption": "B"}
    )
    await _run("label")(
        hass, _conn(), {"id": 3, **base, "name": None, "caption": ""}
    )
    fav = store.list()[0]
    assert "name" not in fav
    assert fav["caption"] == ""
    await _run("label")(
        hass, _conn(), {"id": 4, **base, "name": "  ", "caption": None}
    )
    fav = store.list()[0]
    assert "name" not in fav
    assert "caption" not in fav


async def test_label_too_long_and_unknown(hass, hass_storage):
    entry = _entry(hass)
    store, fav_id = await _one_favorite(hass, entry)
    base = {"entry_id": entry.entry_id, "favorite_id": fav_id}
    ok = _conn()
    await _run("label")(
        hass, ok, {"id": 2, **base, "name": "n" * 40, "caption": None}
    )
    ok.send_error.assert_not_called()
    bad = _conn()
    await _run("label")(
        hass, bad, {"id": 3, **base, "name": "n" * 41, "caption": None}
    )
    assert _error_code(bad) == "invalid_label"
    assert store.list()[0]["name"] == "n" * 40
    unknown = _conn()
    await _run("label")(
        hass,
        unknown,
        {
            "id": 4,
            "entry_id": entry.entry_id,
            "favorite_id": "nope",
            "name": "x",
            "caption": None,
        },
    )
    assert _error_code(unknown) == "not_found"
