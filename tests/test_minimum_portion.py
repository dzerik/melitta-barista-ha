"""Melitta machines never dispense less than 25 ml per component."""

from pathlib import Path

import yaml

from custom_components.melitta_barista.ui_contract import (
    build_capabilities_block,
    build_parameters,
)
from tests.test_ui_contract_parameters import make_melitta_client, make_nivona_client

COMPONENT = Path(__file__).parents[1] / "custom_components" / "melitta_barista"


def test_only_freestyle_machines_get_the_measured_minimum():
    melitta = build_parameters(build_capabilities_block(make_melitta_client()))
    nivona = build_parameters(build_capabilities_block(make_nivona_client()))
    assert melitta["portion_ml"]["c1"]["min"] == 25
    assert nivona["portion_ml"]["c1"]["min"] == 5


def test_service_forms_offer_only_dispensable_amounts():
    services = yaml.safe_load((COMPONENT / "services.yaml").read_text())
    for name in ("brew_freestyle", "save_directkey"):
        number = services[name]["fields"]["portion1_ml"]["selector"]["number"]
        assert number["min"] == 25, name
