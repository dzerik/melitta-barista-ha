"""Entity permissions of the favorites commands, over a real websocket."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.melitta_barista import favorites_api as fa
from custom_components.melitta_barista.const import DOMAIN, MachineType

SOURCE = {"kind": "recipe", "recipe_type": 1}
READ = {"read": True}
CONTROL = {"read": True, "control": True}


@pytest.fixture
async def machines(hass, hass_storage):
    """Two machines with two entities and one favorite each."""
    assert await async_setup_component(hass, "websocket_api", {})
    fa.async_register_favorites_websocket(hass)
    registry = er.async_get(hass)
    result = []
    for name in ("kitchen", "office"):
        entry = MockConfigEntry(domain=DOMAIN, data={})
        entry.add_to_hass(hass)
        entry.runtime_data = SimpleNamespace(
            brand=SimpleNamespace(supported_extensions=frozenset({"HC", "HJ"})),
            machine_type=MachineType.BARISTA_TS,
            directkey_recipes={},
            base_recipes={},
            brew_recipe=AsyncMock(return_value=True),
        )
        ids = [
            registry.async_get_or_create(
                domain, DOMAIN, f"{name}_{domain}", config_entry=entry
            ).entity_id
            for domain in ("sensor", "button")
        ]
        store = await fa.async_get_favorites_store(hass, entry.entry_id)
        fav = await store.async_add(SOURCE, None)
        result.append(
            SimpleNamespace(entry=entry, ids=ids, store=store, fav=fav["id"])
        )
    return result


async def _client(hass, hass_ws_client, user, token, policy):
    user.groups = []
    user.mock_policy({"entities": policy} if policy else {})
    return await hass_ws_client(hass, token)


def _ids(machine, rights):
    return {"entity_ids": {entity_id: rights for entity_id in machine.ids}}


async def _call(ws, command, machine, /, **extra):
    await ws.send_json_auto_id({
        "type": f"melitta_barista/favorites/{command}",
        "entry_id": machine.entry.entry_id,
        **extra,
    })
    return await ws.receive_json()


def _writes(machine):
    return (
        ("add", {"source": {"kind": "recipe", "recipe_type": 2}}),
        ("reorder", {
            "favorite_ids": [machine.fav], "revision": machine.store.revision,
        }),
        ("label", {
            "favorite_id": machine.fav, "name": "x", "caption": None,
            "revision": machine.store.revision,
        }),
        ("refresh_snapshot", {"favorite_id": machine.fav}),
        ("brew", {"favorite_id": machine.fav}),
        ("remove", {"favorite_id": machine.fav}),
    )


async def _assert_denied(ws, machine, commands):
    before, revision = machine.store.list(), machine.store.revision
    for name, extra in commands:
        reply = await _call(ws, name, machine, **extra)
        assert not reply["success"], name
        assert reply["error"]["code"] == "unauthorized", name
    assert machine.store.list() == before
    assert machine.store.revision == revision
    machine.entry.runtime_data.brew_recipe.assert_not_called()


async def test_entry_id_alone_grants_nothing(
    hass, machines, hass_ws_client, hass_read_only_user, hass_read_only_access_token
):
    ws = await _client(
        hass, hass_ws_client, hass_read_only_user, hass_read_only_access_token, None
    )
    kitchen = machines[0]
    await _assert_denied(
        ws, kitchen, (("list", {}), ("subscribe", {}), *_writes(kitchen))
    )


async def test_read_only_user_reads_but_cannot_edit_or_brew(
    hass, machines, hass_ws_client, hass_read_only_user, hass_read_only_access_token
):
    kitchen = machines[0]
    ws = await _client(
        hass, hass_ws_client, hass_read_only_user, hass_read_only_access_token,
        _ids(kitchen, READ),
    )
    assert (await _call(ws, "list", kitchen))["success"]
    await _assert_denied(ws, kitchen, _writes(kitchen))


async def test_control_of_one_machine_does_not_reach_the_other(
    hass, machines, hass_ws_client, hass_read_only_user, hass_read_only_access_token
):
    kitchen, office = machines
    ws = await _client(
        hass, hass_ws_client, hass_read_only_user, hass_read_only_access_token,
        _ids(kitchen, CONTROL),
    )
    await _assert_denied(
        ws, office, (("list", {}), ("subscribe", {}), *_writes(office))
    )
    assert (await _call(ws, "brew", kitchen, favorite_id=kitchen.fav))["success"]
    kitchen.entry.runtime_data.brew_recipe.assert_awaited_once()


async def test_control_of_only_some_entities_is_not_enough(
    hass, machines, hass_ws_client, hass_read_only_user, hass_read_only_access_token
):
    kitchen = machines[0]
    policy = {"entity_ids": {kitchen.ids[0]: CONTROL, kitchen.ids[1]: READ}}
    ws = await _client(
        hass, hass_ws_client, hass_read_only_user, hass_read_only_access_token, policy
    )
    assert (await _call(ws, "list", kitchen))["success"]
    await _assert_denied(ws, kitchen, _writes(kitchen))


async def test_subscription_stops_when_read_access_is_revoked(
    hass, machines, hass_ws_client, hass_read_only_user, hass_read_only_access_token
):
    kitchen = machines[0]
    ws = await _client(
        hass, hass_ws_client, hass_read_only_user, hass_read_only_access_token,
        _ids(kitchen, READ),
    )
    assert (await _call(ws, "subscribe", kitchen))["success"]
    assert (await ws.receive_json())["type"] == "event"
    hass_read_only_user.mock_policy({})
    await kitchen.store.async_add({"kind": "recipe", "recipe_type": 3}, None)
    # The next message is the reply to the ping, not a favorites event.
    await ws.send_json_auto_id({"type": "ping"})
    assert (await ws.receive_json())["type"] == "pong"


async def test_regular_user_group_may_use_everything(
    hass, machines, hass_ws_client, hass_read_only_user, hass_read_only_access_token
):
    kitchen = machines[0]
    ws = await _client(
        hass, hass_ws_client, hass_read_only_user, hass_read_only_access_token, True
    )
    assert not hass_read_only_user.is_admin
    assert (await _call(ws, "list", kitchen))["success"]
    reply = await _call(
        ws, "label", kitchen, favorite_id=kitchen.fav, name="Mine", caption=None,
        revision=kitchen.store.revision,
    )
    assert reply["result"]["favorite"]["name"] == "Mine"
    assert (await _call(ws, "brew", kitchen, favorite_id=kitchen.fav))["success"]


@pytest.mark.parametrize("source", [None, [], "espresso", 3, {}, {"kind": []}])
async def test_malformed_source_is_unsupported(
    hass, machines, hass_ws_client, hass_admin_user, source
):
    """The documented code, not the schema's ``invalid_format``."""
    ws = await hass_ws_client(hass)
    kitchen = machines[0]
    before = kitchen.store.list()
    reply = await _call(ws, "add", kitchen, source=source)
    assert reply["error"]["code"] == "unsupported"
    assert kitchen.store.list() == before


async def test_missing_source_is_invalid_format(hass, machines, hass_ws_client):
    ws = await hass_ws_client(hass)
    reply = await _call(ws, "add", machines[0])
    assert reply["error"]["code"] == "invalid_format"
