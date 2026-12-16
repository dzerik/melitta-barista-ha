"""Statistics retain their own read namespace and live model allowlist."""

from dataclasses import replace
from unittest.mock import AsyncMock

import pytest

from custom_components.melitta_barista._brand_stats import BrandStatsCoordinator
from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.brands.nivona import NivonaProfile
from tests import MOCK_ADDRESS


@pytest.fixture
def statistic_client(mock_bleak_client):
    """Keep real settings guards and substitute only the external HR operation."""
    profile = NivonaProfile()
    client = MelittaBleClient(MOCK_ADDRESS, brand=profile)
    client._client = mock_bleak_client
    client._connected = True
    client._capabilities = profile.capabilities_for("79x")
    client._protocol.read_numerical = AsyncMock(return_value=0)
    client._protocol.write_numerical = AsyncMock(return_value=True)
    return client


@pytest.mark.parametrize("family", ["600", "79x", "9101"])
async def test_nivona_coordinator_reads_counters_and_care_outside_settings(
    hass, statistic_client, family,
):
    """The settings allowlist must not silently suppress declared HR statistics."""
    client = statistic_client
    client._capabilities = client.brand.capabilities_for(family)
    observed = []

    async def read_numerical(_write, register):
        observed.append(register)
        return {200: 7, 600: 31}.get(register)

    client._protocol.read_numerical.side_effect = read_numerical
    coordinator = BrandStatsCoordinator(hass, client)
    coordinator.set_descriptors(client.capabilities.stats)
    try:
        await coordinator.request_refresh()
        assert coordinator.values == {200: 7, 600: 31}
        assert 200 in observed
        assert 600 in observed
    finally:
        coordinator.close()


async def test_statistic_read_returns_raw_packed_value(statistic_client):
    """Masking belongs to presentation, not the HR read contract."""
    client = statistic_client
    client._protocol.read_numerical.return_value = 0x12340007
    assert await client.read_statistic(209) == 0x12340007
    client._protocol.read_numerical.assert_awaited_once_with(client._write_ble, 209)


@pytest.mark.parametrize("capabilities", [None, "600", "empty"])
async def test_statistic_read_rejects_address_outside_live_model(
    statistic_client, capabilities,
):
    """A stale 79x descriptor must not authorize HR on a different model."""
    client = statistic_client
    if capabilities == "empty":
        client._capabilities = replace(client.capabilities, stats=())
    elif capabilities is None:
        client._capabilities = None
    else:
        client._capabilities = client.brand.capabilities_for(capabilities)
    assert await client.read_statistic(213) is None
    client._protocol.read_numerical.assert_not_awaited()


async def test_statistic_read_rejects_unknown_addresses_and_disconnected_client(
    statistic_client,
):
    """Generic settings and arbitrary addresses are not statistics permissions."""
    client = statistic_client
    for register in (11, 101, 99999):
        assert await client.read_statistic(register) is None
    client._connected = False
    assert await client.read_statistic(200) is None
    client._protocol.read_numerical.assert_not_awaited()


async def test_statistic_namespace_does_not_enable_setting_reads_or_writes(
    statistic_client,
):
    """A supported statistic must not become a writable/readable setting."""
    client = statistic_client
    assert await client.read_setting(200) is None
    assert await client.read_setting(600) is None
    with pytest.raises(ValueError):
        await client.write_setting(200, 1)
    client._protocol.read_numerical.assert_not_awaited()
    client._protocol.write_numerical.assert_not_awaited()


@pytest.mark.parametrize("terminal_message", [0, 3])
@pytest.mark.parametrize("firmware", [None, "0253C021B15"])
async def test_795_reads_rinse_counters_first_at_next_clear_ready(
    hass, statistic_client, terminal_message, firmware,
):
    """A short idle interval after either recorded rinse must reach both care counters."""
    import struct

    client = statistic_client
    client._firmware = firmware
    profile = client.brand
    caps = profile.capabilities_for_model("795000000000000")
    client._capabilities = caps
    coordinator = BrandStatsCoordinator(hass, client)
    coordinator.set_descriptors(caps.stats)

    def feed(process, message, raw):
        status = profile.parse_status(
            caps.family_key, struct.pack(">hhhh", process, 0, message, raw),
            status_profile_key=caps.status_profile_key,
        )
        client._on_status(status)

    try:
        feed(13, 0, 0)
        feed(13, 0, 942)
        feed(8, terminal_message, 0)
        if terminal_message:
            await hass.async_block_till_done()
            client._protocol.read_numerical.assert_not_awaited()
            feed(8, 0, 0)
        await hass.async_block_till_done()
        registers = [call.args[1] for call in client._protocol.read_numerical.await_args_list]
        assert registers[0] == 216
        assert registers.count(216) == 1
        if firmware == "0253C021B15":
            assert 217 not in registers
            assert 218 not in registers
            assert registers[registers.index(215) + 1] == 219
        else:
            assert registers[1] == 217
            assert registers.count(217) == 1
    finally:
        coordinator.close()


async def test_nicr778_care_signals_can_be_compared_independently(hass, statistic_client):
    client = statistic_client
    caps = client.brand.capabilities_for_dis_model({"model": "NICR 778"})
    assert caps is not None
    client._capabilities = caps
    readings = {105: 1, 620: 90, 621: 0, 630: 1, 640: 30, 641: 1, 642: 0}
    client._protocol.read_numerical.side_effect = lambda _write, register: readings.get(register)
    coordinator = BrandStatsCoordinator(hass, client)
    coordinator.set_descriptors(caps.stats)
    try:
        await coordinator.request_refresh()
        assert {k: coordinator.values.get(k) for k in readings} == readings
        ids = {d.key: d.stat_id for d in caps.stats}
        assert ids["frother_clean_warning"] == 621
        assert ids["frother_rinse_warning"] == 630
        assert ids["filter_warning"] == 641
        assert ids["care_flag_642"] == 642
        for register in (630, 642):
            with pytest.raises(ValueError):
                await client.write_setting(register, 1)
        client._protocol.write_numerical.assert_not_awaited()
    finally:
        coordinator.close()


@pytest.mark.parametrize("model", ["NICR 779", "NICR 756", None])
def test_unconfirmed_models_keep_the_family_care_reads(model):
    profile = NivonaProfile()
    caps = profile.capabilities_for_dis_model({"model": model}) if model else profile.capabilities_for("700")
    assert caps is not None
    assert {d.stat_id for d in caps.stats}.isdisjoint({630, 642})


def test_nicr778_care_sensor_follows_live_model(statistic_client):
    from unittest.mock import MagicMock
    from custom_components.melitta_barista.sensor import BrandStatSensor

    client = statistic_client
    caps = client.brand.capabilities_for_dis_model({"model": "NICR 778"})
    client._capabilities = caps
    care = next(stat for stat in caps.stats if stat.stat_id == 642)
    sensor = BrandStatSensor(client, MagicMock(), "Coffee", care, MagicMock())
    assert sensor.available
    client._capabilities = client.brand.capabilities_for("700")
    assert not sensor.available


@pytest.mark.parametrize(("model", "firmware", "supported"), [
    ("795", "0253C021B15", False),
    ("795", "other", True),
    ("796", "0253C021B15", True),
])
async def test_rejected_counters_are_skipped_only_on_confirmed_firmware(
    statistic_client, model, firmware, supported,
):
    """The reported NICR 795 rejects HR 217 and 218; neighboring counters still refresh."""
    client = statistic_client
    client._capabilities = client.brand.capabilities_for_dis_model({"model": f"NICR {model}"})
    client._firmware = firmware
    await client.read_statistic(216)
    for register in (217, 218):
        value = await client.read_statistic(register)
        assert (value is not None) is supported
    await client.read_statistic(220)
    assert [call.args[1] for call in client._protocol.read_numerical.await_args_list] == (
        [216, 217, 218, 220] if supported else [216, 220]
    )


@pytest.mark.parametrize(("model", "firmware", "skip"), [
    ("795", "0253C021B15", True),
    ("795", "other", False),
    ("795", None, False),
    ("796", "0253C021B15", False),
    (None, "0253C021B15", False),
])
async def test_reconnect_setting_reads_follow_identified_model_and_firmware(
    statistic_client, model, firmware, skip,
):
    """Cover both clock readers and the settings queued on the reported reconnect."""
    client = statistic_client
    if model is not None:
        client._capabilities = client.brand.capabilities_for_dis_model({"model": f"NICR {model}"})
    client._firmware = firmware
    rejected = [20, 22, 11, 91, 16, 18, 20]
    supported = [13, 12, 101]
    for register in rejected + supported:
        value = await client.read_setting(register)
        assert value == (None if skip and register in rejected else 0)
    assert [call.args[1] for call in client._protocol.read_numerical.await_args_list] == (
        supported if skip else rejected + supported
    )
