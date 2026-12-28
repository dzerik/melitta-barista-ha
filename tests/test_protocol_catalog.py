"""Protocol catalog validation and model-specific debugger consistency."""

from pathlib import Path
import json
import struct

import pytest

from custom_components.melitta_barista import debug_trace, panel_api, protocol, protocol_catalog
from custom_components.melitta_barista.brands import get_profile
from custom_components.melitta_barista.debug_registers import registers

from .test_ble_debugger_operations import client_for, fields, session


@pytest.mark.parametrize(("before", "after"), [
    ("version: 1", "version: 1\nversion: 1"),
    ("version: 1", "version: 2"),
    ("HR: {tx: 2", "HR: {tx: 4"),
    ("'758': [106]", "'758': [999]"),
    ("HX: {tx: 0, rx: 8}", "HX: {tx: 0, rx: 12}"),
    ("rx: 0, encrypted: false", "rx: 0, encrypted: true"),
    ("request: [register, value]", "request: [value, register]"),
    ("options: switch", "options: undefined"),
    ("is_verified: false, options: switch, access: ro", "is_verified: false, options: switch, access: rw"),
    ("statistics: [counts_600, care_600]", "statistics: [counts_600, counts_600]"),
    ("statistics: [counts_600, care_600]", "statistics: [missing]"),
    ("build: 21008, code: 5", "build: 21008, code: 4"),
    ("min: 0, max: 2", "min: 1, max: 2"),
    ("total_cups: 150", "total_cups: 100"),
])
def test_bad_bundled_catalog_is_rejected(before, after):
    source = Path(protocol_catalog.__file__).with_suffix(".yaml").read_text(encoding="utf-8")
    assert before in source
    with pytest.raises(ValueError):
        protocol_catalog._load(source.replace(before, after, 1))


def test_catalog_command_shapes_follow_codec():
    client = client_for("8302")
    debug = session(client)
    commands = debug.catalog()["commands"]
    assert commands == {
        "HR": {"payload_size": 2, "request": ["register"]},
        "HW": {"payload_size": 6, "request": ["register", "value"]},
    }
    for cmd, value in (("HR", None), ("HW", 2)):
        assert len(protocol.encode_numerical_request(22, value)) == commands[cmd]["payload_size"]
    assert protocol.KNOWN_COMMANDS["HR"] == (6, True)
    assert protocol.KNOWN_COMMANDS["HX"] == (8, True)
    assert protocol.KNOWN_COMMANDS["A"] == (0, False)
    assert "HW" not in protocol.KNOWN_COMMANDS
    assert "statistic:150" not in fields(debug)
    client._client.write_gatt_char.assert_not_called()


def test_catalog_coverage_and_packed_counters():
    nivona = get_profile("nivona")
    assert set(protocol_catalog.CATALOG.nivona.families) == set(nivona.families)
    for family in nivona.families:
        caps = nivona.capabilities_for(family)
        rows = list(registers(nivona, caps, None))
        assert len(rows) == len(set(r.register for r in rows))
        assert all(not r.writable for r in rows if r.read == "read_statistic")
        assert {r.register for r in rows if r.writable} == {
            r.setting_id for r in caps.settings if r.is_verified and r.is_writable
        }
    assert not any(r.register == 105 for r in registers(nivona, nivona.capabilities_for("8000"), None))
    result = debug_trace.decode_hex("nivona", "application", "485200d700030002", variant="79x")
    assert result["fields"][-1]["interpretation"] == 2


def test_model_exclusion_applies_to_builder_and_passive_decode():
    client = client_for("758")
    assert "setting:106" not in fields(session(client))
    payload = bytes.fromhex("006a00000001")
    assert debug_trace.preview_reply("nivona", client.capabilities, "HR", payload) is None
    sibling = client_for("778")
    assert "setting:106" in fields(session(sibling))
    assert debug_trace.preview_reply("nivona", sibling.capabilities, "HR", payload)["meaning"] == "constant"


async def test_live_decoder_uses_build_only_for_matching_variant(hass):
    from .test_ble_debugger_ws import browser, machine, request

    entry = machine(hass, {"ble_debugger": True})
    client = entry.runtime_data = client_for("8302")
    client._firmware = "830221008"
    panel_api.async_register_panel_websocket(hass)
    ws = browser()
    token = (await request(hass, ws, "open", entry))["session_id"]
    for variant, label in (("barista_ts", "16 h"), ("barista_t", None)):
        result = await request(
            hass, ws, "decode", entry, session_id=token, profile="melitta", variant=variant,
            layer="application", hex="4852000d00000005", direction="rx",
        )
        assert result["fields"][-1]["interpretation"] == label
    client._client.write_gatt_char.assert_not_called()


def test_fragmented_recipe_has_one_checked_summary_and_no_private_payload():
    client = client_for("8601")
    trace = debug_trace.TraceBuffer()
    client.set_debug_trace(trace)
    coffee = protocol.RecipeComponent(process=1, portion=8)
    milk = protocol.RecipeComponent(process=2, shots=0, portion=20)
    header = struct.pack(">hB", 213, 13) + coffee.to_bytes() + milk.to_bytes()
    payload = (header + b"PRIVATE").ljust(66, b"\0")
    packet = client._protocol.build_frame("HC", payload, include_key_prefix=False)
    assert len(packet) == 71
    for offset in range(0, 60, 20):
        client._on_notification(0, packet[offset:offset+20])
    assert all("decoded" not in r for r in panel_api._recent_frames(client))
    client._on_notification(0, packet[60:])
    rows = panel_api._recent_frames(client)
    assert [r["len"] for r in rows] == [20, 20, 20, 11]
    assert rows[-1]["wire_size"] == 71
    summary, = rows[-1]["decoded"]
    assert (summary["cmd"], summary["recipe_id"], summary["name"]) == ("HC", 213, "Cappuccino")
    assert [(c["process"], c["shots"], c["portion_ml"]) for c in summary["components"]] == [
        ("coffee", "one", 40), ("milk", "none", 100),
    ]
    assert rows == panel_api._recent_frames(client)
    export = trace.export([1])
    assert "PRIVATE" not in json.dumps([summary, export])
    assert b"PRIVATE".hex() not in json.dumps([summary, export])
    imported, = debug_trace.import_trace(json.dumps(export))["rows"]
    assert (imported["operation"], imported["value"], imported["recipe_type"]) == ("HC", 213, 13)
    assert imported["hex"] is None
    for invalid in [{"value": True}, {"recipe_type": 256}, {"profile": "nivona"}]:
        export["rows"] = [{**imported, **invalid}]
        with pytest.raises(ValueError):
            debug_trace.import_trace(json.dumps(export))
    client._client.write_gatt_char.assert_not_called()


def test_bad_recipe_or_other_brand_never_decoded():
    assert debug_trace.preview_reply("nivona", None, "HC", bytes(66)) is None
    assert debug_trace.preview_reply("melitta", None, "HC", bytes(19)) is None
    client = client_for("8601")
    bad = bytearray(client._protocol.build_frame("HC", bytes(66), include_key_prefix=False))
    bad[-2] ^= 1
    client._on_notification(0, bad[:20])
    client._on_notification(0, bad[20:])
    assert all("decoded" not in row and "wire_size" not in row for row in panel_api._recent_frames(client))


@pytest.mark.parametrize(("firmware", "label"), [
    ("830221007", "Off"), ("830221008", "16 h"), ("8302bad", None), (None, None),
])
def test_timer_preview_and_incoming_reply_agree(firmware, label):
    client = client_for("8302")
    client._firmware = firmware
    active = session(client)
    options = fields(active)["setting:13"]["options"]
    assert {r["value"]: r["label"] for r in options}.get(5) == label
    data = bytes.fromhex("000d00000005")
    reply = debug_trace.preview_reply("melitta", client.capabilities, "HR", data, firmware=firmware)
    assert reply["meaning"] == label
    if label is not None:
        assert active.preview("admin", "write_setting", "setting:13", 5)["encoded_hex"] == data.hex()
    else:
        with pytest.raises(ValueError, match="invalid_value"):
            active.preview("admin", "write_setting", "setting:13", 5)
    client._client.write_gatt_char.assert_not_called()


def test_nicr795_filter_flag_keeps_identity_and_raw_value():
    brand = get_profile("nivona")
    for model in ("795", "796", "960"):
        caps = brand.capabilities_for_dis_model({"model": f"NICR {model}"})
        flag = next(row for row in caps.stats if row.stat_id == 641)
        assert flag.key == ("filter_status" if model == "795" else "filter_warning")
        assert (flag.entity_key or flag.key) == "filter_warning"
        assert flag.unit is None and flag.value_mask is None
        assert flag.is_diagnostic


def test_reject_statistic_label_for_non_statistic():
    source = Path(protocol_catalog.__file__).with_suffix(".yaml").read_text(encoding="utf-8")
    assert "641: {key: filter_status," in source
    with pytest.raises(ValueError):
        protocol_catalog._load(source.replace("641: {key: filter_status,", "104: {key: filter_status,"))
