"""Fresh and cached samples must remain distinguishable in shared issue reports."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from custom_components.melitta_barista.brands.nivona import NivonaProfile
from custom_components.melitta_barista import debug_snapshots as snapshots


def machine(model="NICR 778"):
    brand = NivonaProfile()
    caps = brand.capabilities_for_dis_model({"model": model})
    return SimpleNamespace(
        brand=brand, capabilities=caps, connected=True, status=SimpleNamespace(is_ready=True),
        model_name=model, firmware_version="1.2", address="private",
        read_statistic=AsyncMock(), read_setting=AsyncMock(),
    )


def ops(client):
    fields = [{
        "field": f"statistic:{s.stat_id}", "title": s.title, "unit": s.unit,
        "operations": ["read_statistic"],
    } for s in client.capabilities.stats]

    async def read(field):
        raw = await client.read_statistic(int(field.split(":")[1]))
        return {"raw": raw, "value": raw, "status": "read" if raw is not None else "no_response"}

    return SimpleNamespace(catalog=lambda: {"fields": fields}, read=read)


async def test_care_snapshot_preserves_zero_partial_failure_and_source(hass):
    client = machine()
    client.read_statistic.side_effect = [0, 1, None, TimeoutError()]
    result = await snapshots.capture_snapshot(
        hass, client, ["statistic:621", "statistic:630", "statistic:641", "statistic:642"], guard=lambda: None, operations=ops(client),
    )
    assert [row["raw"] for row in result["samples"]] == [0, 1, None, None]
    assert [row["source"] for row in result["samples"]] == ["ble", "ble", "missing", "missing"]
    assert result["samples"][3]["status"] == "timeout"
    assert result["started_at"] <= result["samples"][0]["at"] <= result["finished_at"]
    assert "private" not in str(result)


async def test_validate_entire_selection_before_any_io(hass):
    client = machine("NICR 779")
    with pytest.raises(ValueError):
        await snapshots.capture_snapshot(hass, client, ["statistic:621", "statistic:642"], guard=lambda: None, operations=ops(client))
    client.read_statistic.assert_not_awaited()


async def test_guard_failure_stops_reads(hass):
    client = machine()
    guard = Mock(side_effect=[None, PermissionError("disabled")])
    with pytest.raises(PermissionError):
        await snapshots.capture_snapshot(hass, client, ["statistic:621", "statistic:630"], guard=guard, operations=ops(client))
    assert client.read_statistic.await_count <= 1


async def test_disconnect_preserves_first_sample_and_skips_remaining_reads(hass):
    client = machine()

    async def read(register):
        if register == 630:
            client.connected = False
            raise ValueError("stale_session")
        return 1

    client.read_statistic.side_effect = read
    result = await snapshots.capture_snapshot(
        hass, client, ["statistic:621","statistic:630","statistic:641"],
        guard=lambda: None, operations=ops(client),
    )
    assert [s["status"] for s in result["samples"]] == ["read", "disconnected", "disconnected"]
    assert client.read_statistic.await_count == 2


async def test_cached_zero_is_not_a_wire_value(hass):
    from homeassistant.helpers import entity_registry as er

    client = machine()
    descriptor = next(d for d in client.capabilities.stats if d.stat_id == 641)
    entity = er.async_get(hass).async_get_or_create(
        "sensor", "melitta_barista", f"{client.address}_stat_{descriptor.entity_key or descriptor.key}",
    )
    hass.states.async_set(entity.entity_id, "0")
    client.read_statistic.return_value = None
    data = await snapshots.capture_snapshot(
        hass, client, ["statistic:641"], guard=lambda: None, operations=ops(client),
    )
    row = data["samples"][0]
    assert (row["source"], row["raw"], row["value"]) == ("ha", None, "0")
    assert row["at"] == hass.states.get(entity.entity_id).last_updated.isoformat()


async def test_cached_text_never_enters_a_numeric_register_export(hass):
    from homeassistant.helpers import entity_registry as er

    client = machine()
    desc = next(d for d in client.capabilities.stats if d.stat_id == 641)
    entity = er.async_get(hass).async_get_or_create(
        "sensor", "melitta_barista", f"{client.address}_stat_{desc.entity_key or desc.key}",
    )
    hass.states.async_set(entity.entity_id, "private text")
    client.read_statistic.return_value = None
    data = await snapshots.capture_snapshot(
        hass, client, ["statistic:641"], guard=lambda: None, operations=ops(client),
    )
    assert data["samples"][0]["source"] == "missing"
    assert "private text" not in str(data)
