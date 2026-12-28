"""Tests for the favorites websocket commands (handlers called directly)."""

from __future__ import annotations

import asyncio
import inspect
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.melitta_barista import favorites_api as fa
from custom_components.melitta_barista.brands.nivona import NivonaProfile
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
    er.async_get(hass).async_get_or_create(
        "sensor", DOMAIN, f"{entry.entry_id}_state", config_entry=entry
    )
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


async def test_unknown_brand_unsupported(hass, hass_storage):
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
    conn = _conn(is_admin=True)
    await _run("list")(hass, conn, {"id": 1, "entry_id": "nope"})
    assert _error_code(conn) == "entry_not_found"


async def test_entry_without_client_is_no_device(hass, hass_storage):
    entry = MockConfigEntry(domain=DOMAIN, data={})
    entry.add_to_hass(hass)
    entry.runtime_data = None
    conn = _conn(is_admin=True)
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
            "caption": "Julia",
            "revision": store.revision,
        },
    )
    conn.send_error.assert_not_called()
    result = conn.send_result.call_args.args[1]
    assert result["favorite"]["name"] == "Mein Kaffee"
    assert result["favorite"]["caption"] == "Julia"
    events = _events(sub)
    assert events[-1]["event"]["favorites"][0]["name"] == "Mein Kaffee"
    assert events[-1]["event"]["favorites"][0]["caption"] == "Julia"


async def test_label_null_removes_and_empty_caption_hides(hass, hass_storage):
    entry = _entry(hass)
    store, fav_id = await _one_favorite(hass, entry)
    base = {"entry_id": entry.entry_id, "favorite_id": fav_id}
    await _run("label")(
        hass, _conn(), {"id": 2, **base, "name": "A", "caption": "B",
         "revision": store.revision}
    )
    await _run("label")(
        hass, _conn(), {"id": 3, **base, "name": None, "caption": "",
         "revision": store.revision}
    )
    fav = store.list()[0]
    assert "name" not in fav
    assert fav["caption"] == ""
    await _run("label")(
        hass, _conn(), {"id": 4, **base, "name": "  ", "caption": None,
         "revision": store.revision}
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
        hass, ok, {"id": 2, **base, "name": "n" * 40, "caption": None,
         "revision": store.revision}
    )
    ok.send_error.assert_not_called()
    bad = _conn()
    await _run("label")(
        hass, bad, {"id": 3, **base, "name": "n" * 41, "caption": None,
         "revision": store.revision}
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
            "revision": store.revision,
        },
    )
    assert _error_code(unknown) == "not_found"


async def test_stale_label_is_rejected(hass, hass_storage):
    entry = _entry(hass)
    store, fav_id = await _one_favorite(hass, entry)
    stale = store.revision
    base = {"entry_id": entry.entry_id, "favorite_id": fav_id, "caption": None}
    await _run("label")(
        hass, _conn(), {"id": 2, **base, "name": "First", "revision": stale}
    )
    late = _conn()
    await _run("label")(
        hass, late, {"id": 3, **base, "name": "Second", "revision": stale}
    )
    assert _error_code(late) == "stale_revision"
    assert store.list()[0]["name"] == "First"


@pytest.mark.parametrize("command", ["list", "subscribe"])
async def test_unknown_model_is_a_temporary_error(hass, hass_storage, command):
    """Before the first handshake the model is unknown, not unsupported."""
    client = _client()
    client.machine_type = None
    entry = _entry(hass, client)
    msg = {"id": 1, "entry_id": entry.entry_id}
    conn = _conn()
    await _run(command)(hass, conn, msg)
    assert _error_code(conn) == "client_not_ready"
    assert conn.subscriptions == {}
    # The same request works once the machine has reported its model.
    client.machine_type = MachineType.BARISTA_TS
    conn = _conn()
    await _run(command)(hass, conn, msg)
    conn.send_error.assert_not_called()


async def test_other_brand_stays_unsupported_without_a_model(hass, hass_storage):
    client = _client(ext=())
    client.machine_type = None
    entry = _entry(hass, client)
    conn = _conn()
    await _run("subscribe")(hass, conn, {"id": 1, "entry_id": entry.entry_id})
    assert _error_code(conn) == "unsupported"


async def test_unknown_model_does_not_mark_favorites_unavailable(hass, hass_storage):
    entry = _entry(hass)
    store = await fa.async_get_favorites_store(hass, entry.entry_id)
    await store.async_add(_src(1), None)
    sub = _conn()
    await _run("subscribe")(hass, sub, {"id": 1, "entry_id": entry.entry_id})
    # The entry reloads; the new client has not talked to the machine yet.
    entry.runtime_data = _client()
    entry.runtime_data.machine_type = None
    await store.async_add(_src(2), None)
    assert [f["available"] for f in _events(sub)[-1]["event"]["favorites"]] == [
        True, True,
    ]


async def test_available_follows_the_current_machine(hass, hass_storage):
    entry = _entry(hass)
    store = await fa.async_get_favorites_store(hass, entry.entry_id)
    kept = {"kind": "directkey", "profile": 4, "category": "espresso"}
    gone = {"kind": "directkey", "profile": 8, "category": "espresso"}
    await store.async_add(kept, None)
    fav = await store.async_add(gone, {"name": "old"})
    sub = _conn()
    await _run("subscribe")(hass, sub, {"id": 1, "entry_id": entry.entry_id})
    assert [f["available"] for f in _events(sub)[-1]["event"]["favorites"]] == [
        True, True,
    ]
    # The entry reloads with a model that has only four user profiles.
    entry.runtime_data = _client()
    entry.runtime_data.machine_type = MachineType.BARISTA_T
    await store.async_add(_src(0), None)
    assert [f["available"] for f in _events(sub)[-1]["event"]["favorites"]] == [
        True, False, True,
    ]
    conn = _conn()
    await _run("refresh_snapshot")(
        hass, conn, {"id": 2, "entry_id": entry.entry_id, "favorite_id": fav["id"]}
    )
    assert _error_code(conn) == "source_unavailable"
    assert store.list()[1]["snapshot"] == {"name": "old"}
    # Computed per machine, never written to the store.
    assert all("available" not in f for f in store.list())


async def test_two_machines_keep_separate_lists(hass, hass_storage):
    first, second = _entry(hass), _entry(hass)
    sub = _conn()
    await _run("subscribe")(hass, sub, {"id": 1, "entry_id": second.entry_id})
    store, fav_id = await _one_favorite(hass, first)
    other = await fa.async_get_favorites_store(hass, second.entry_id)
    assert other.list() == []
    assert len(_events(sub)) == 1
    # The same source is no duplicate on the other machine.
    await _run("add")(
        hass, _conn(), {"id": 2, "entry_id": second.entry_id, "source": _src(1)}
    )
    assert len(other.list()) == 1
    # A favorite ID does not work through the other machine's entry.
    conn = _conn()
    await _run("remove")(
        hass, conn, {"id": 3, "entry_id": second.entry_id, "favorite_id": fav_id}
    )
    assert _error_code(conn) == "not_found"
    assert len(store.list()) == 1


async def test_concurrent_labels_accept_exactly_one(hass, hass_storage):
    entry = _entry(hass)
    store, fav_id = await _one_favorite(hass, entry)
    conns = [_conn() for _ in range(5)]
    revision = store.revision
    await asyncio.gather(*(
        _run("label")(
            hass, conn,
            {"id": 9, "entry_id": entry.entry_id, "favorite_id": fav_id,
             "name": f"N{index}", "caption": None, "revision": revision},
        )
        for index, conn in enumerate(conns)
    ))
    assert sum(conn.send_result.called for conn in conns) == 1
    assert [_error_code(c) for c in conns if c.send_error.called] == [
        "stale_revision"
    ] * 4


async def test_reload_with_another_model_updates_open_subscriptions(
    hass, hass_storage
):
    """A changed machine reaches the dashboard without a list edit."""
    from unittest.mock import patch

    from . import MOCK_CONFIG_DATA
    from .test_init import _mock_client

    def _machine(machine_type):
        client = _mock_client()
        client.machine_type = machine_type
        client.directkey_recipes = {}
        client.base_recipes = {}
        return client

    before = _machine(MachineType.BARISTA_TS)
    after = _machine(None)  # the model is unknown until the first handshake
    entry = MockConfigEntry(
        domain=DOMAIN, data=MOCK_CONFIG_DATA, unique_id="aabbccddeeff"
    )
    entry.add_to_hass(hass)
    with (
        patch(
            "custom_components.melitta_barista.MelittaBleClient",
            side_effect=[before, after],
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_ble_device_from_address",
            return_value=None,
        ),
        patch(
            "custom_components.melitta_barista.bluetooth.async_register_callback",
            return_value=lambda: None,
        ),
    ):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        store = await fa.async_get_favorites_store(hass, entry.entry_id)
        slot8 = {"kind": "directkey", "profile": 8, "category": "espresso"}
        await store.async_add(slot8, None)
        sub = _conn(is_admin=True)
        await _run("subscribe")(hass, sub, {"id": 1, "entry_id": entry.entry_id})
        assert _events(sub)[-1]["event"]["favorites"][0]["available"] is True
        revision = store.revision
        seen = len(_events(sub))

        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        # The reload itself resends the list. Still pending: nothing may turn
        # unavailable yet.
        assert len(_events(sub)) == seen + 1
        assert _events(sub)[-1]["event"]["favorites"][0]["available"] is True

        after.machine_type = MachineType.BARISTA_T
        for call in after.add_connection_callback.call_args_list:
            if call.args[0].__name__ == "_refresh_favorites":
                call.args[0](True)
    event = _events(sub)[-1]["event"]
    assert event["favorites"][0]["available"] is False
    # The list itself did not change, so pending edits stay valid.
    assert event["revision"] == store.revision == revision


async def test_notify_uses_the_reloaded_client(hass, hass_storage):
    entry = _entry(hass)
    store = await fa.async_get_favorites_store(hass, entry.entry_id)
    await store.async_add(
        {"kind": "directkey", "profile": 8, "category": "espresso"}, None
    )
    sub = _conn()
    await _run("subscribe")(hass, sub, {"id": 1, "entry_id": entry.entry_id})
    entry.runtime_data = _client()
    entry.runtime_data.machine_type = MachineType.BARISTA_T
    store.async_notify()
    assert len(_events(sub)) == 2
    assert _events(sub)[-1]["event"]["favorites"][0]["available"] is False


def _nivona():
    brand = NivonaProfile()
    return SimpleNamespace(
        address="test-nivo", brand=brand, capabilities=brand.capabilities_for("9101"),
        my_coffee_slots=[{"enabled": 1}, {"enabled": 0}],
        my_coffee_names={0: "Morning"}, brew_mycoffee_slot=AsyncMock(return_value=True),
        brew_nivona=AsyncMock(return_value=True),
    )


async def test_nivona_favorites_brew_from_current_catalog_and_enabled_slots(hass, hass_storage):
    client = _nivona()
    entry = _entry(hass, client)
    msg = {"id": 1, "entry_id": entry.entry_id}
    conn = _conn()
    for source in (
        {"kind": "catalog", "recipe_id": 0, "name_key": "coffee"},
        {"kind": "mycoffee", "slot": 0},
    ):
        await _run("add")(hass, conn, {**msg, "source": source})
        conn.send_error.assert_not_called()
        fav = conn.send_result.call_args.args[1]["favorite"]
        assert fav["source"] == source and fav["available"]
        await _run("brew")(hass, conn, {**msg, "favorite_id": fav["id"]})
        conn.send_error.assert_not_called()
    client.brew_nivona.assert_awaited_once_with(0, None)
    client.brew_mycoffee_slot.assert_awaited_once_with(0)
    assert fav["current_name"] == "Morning"
    client.my_coffee_slots[0]["enabled"] = 0
    await _run("brew")(hass, conn, {**msg, "favorite_id": fav["id"]})
    assert _error_code(conn) == "source_unavailable"
    client.brew_mycoffee_slot.assert_awaited_once()
    client.capabilities = client.brand.capabilities_for("700")
    await _run("list")(hass, conn, msg)
    assert not any(f["available"] for f in conn.send_result.call_args.args[1]["favorites"])


async def test_nivona_favorites_reject_wrong_machine_and_invalid_sources(hass, hass_storage):
    client = _nivona()
    msg = {"id": 1, "entry_id": _entry(hass, client).entry_id}
    for source in (
        _src(0), {"kind": "directkey", "profile": 0, "category": "espresso"},
        {"kind": "catalog", "recipe_id": 0, "name_key": "espresso"},
        {"kind": "catalog", "recipe_id": False, "name_key": "coffee"},
        *({"kind": "mycoffee", "slot": n} for n in (False, -1, 1, 2, 16, "0")),
    ):
        conn = _conn()
        await _run("add")(hass, conn, {**msg, "source": source})
        assert _error_code(conn) == "unsupported"
    client.brew_nivona.assert_not_awaited()
    client.brew_mycoffee_slot.assert_not_awaited()
