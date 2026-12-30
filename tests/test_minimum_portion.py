"""Reported dispense limits are model-specific and distinct from storage."""

from pathlib import Path

import yaml

from custom_components.melitta_barista.const import MachineType
from custom_components.melitta_barista.brands import get_profile
from tests.test_number import _mock_client, _run_setup

from custom_components.melitta_barista.ui_contract import (
    build_capabilities_block,
    build_parameters,
)
from tests.test_ui_contract_parameters import make_melitta_client, make_nivona_client

COMPONENT = Path(__file__).parents[1] / "custom_components" / "melitta_barista"


def test_only_verified_families_get_the_measured_minimum():
    melitta = build_parameters(build_capabilities_block(make_melitta_client()))
    nivona = build_parameters(build_capabilities_block(make_nivona_client()))
    assert melitta["portion_ml"]["c1"]["min"] == 25
    assert nivona["portion_ml"]["c1"]["min"] == 5
    single = make_melitta_client("barista_t", MachineType.BARISTA_T)
    assert build_parameters(build_capabilities_block(single))["portion_ml"]["c1"]["min"] == 5
    assert build_parameters({"supports_freestyle": True})["portion_ml"]["c1"]["min"] == 5


def test_shared_service_forms_still_accept_all_storable_amounts():
    services = yaml.safe_load((COMPONENT / "services.yaml").read_text())
    for name in ("brew_freestyle", "save_directkey"):
        number = services[name]["fields"]["portion1_ml"]["selector"]["number"]
        assert number["min"] == 5, name


async def test_minimum_tracks_discovery_and_preserves_inactive_zero(hass):
    client = _mock_client()
    client.machine_type = None
    entities = await _run_setup(hass, client)
    one, two = [next(e for e in entities if e.unique_id.endswith(key))
                for key in ("freestyle_portion_1", "freestyle_portion_2")]
    assert (one.native_min_value, two.native_min_value) == (5, 0)
    client.capabilities = get_profile("melitta").capabilities_for("barista_ts")
    for model in (None, MachineType.BARISTA_T):
        client.machine_type = model
        assert one.native_min_value == 5
    client.machine_type = MachineType.BARISTA_TS
    assert (one.native_min_value, two.native_min_value) == (25, 0)
    client.capabilities = get_profile("melitta").capabilities_for("barista_t")
    assert (one.native_min_value, two.native_min_value) == (5, 0)


def test_ts_fallback_without_matching_machine_type_is_not_a_measurement():
    for model in (None, MachineType.BARISTA_T):
        client = make_melitta_client("barista_ts", model)
        block = build_capabilities_block(client)
        assert "minimum_dispense_ml" not in block
        assert build_parameters(block)["portion_ml"]["c1"]["min"] == 5


def test_unidentified_machine_gets_legacy_range():
    from custom_components.melitta_barista.ble_client import MelittaBleClient

    client = MelittaBleClient("AA:BB:CC:DD:EE:FF")
    client._capabilities = client._fallback_capabilities()
    assert client.machine_type is None
    assert "minimum_dispense_ml" not in build_capabilities_block(client)
