"""Passive, entry-local traces and pure offline decoding."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest

from custom_components.melitta_barista import debug_trace
from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.brands import get_profile
from custom_components.melitta_barista.protocol import CommandAborted


@pytest.mark.parametrize(
    ("brand", "variant", "raw", "expected"),
    [
        ("melitta", "barista_ts", "48580003000204010032", [(0, 2), (2, 2), (4, 2), (6, 1), (7, 1), (8, 2)]),
        ("nivona", "778", "48580008000200040032", [(0, 2), (2, 2), (4, 2), (6, 2), (8, 2)]),
    ],
)
def test_brand_specific_status_fields(brand, variant, raw, expected):
    result = debug_trace.decode_hex(brand, "application", raw, variant=variant)
    assert result["status"] == "complete"
    fields = result["fields"]
    assert [(f["offset"], f["length"]) for f in fields] == expected
    assert "".join(f["hex"] for f in fields) == raw
    assert fields[-1]["value"] == 50
    if brand == "nivona":
        assert fields[3]["interpretation"] == "fill_water"


@pytest.mark.parametrize("wire", [13, 14, 15, 16, 17, 19])
def test_nicr795_care_progress_distinguishes_wire_and_interpreted_units(wire):
    fields = debug_trace.decode_hex("nivona", "application", f"4858{wire:04x}0000000001f4", variant="795")["fields"]
    progress = fields[-1]
    assert (progress["value"], progress["unit"]) == (500, "‰")
    assert (progress["interpretation"], progress["interpretation_unit"]) == (50, "%")


def test_statistic_preserves_packed_raw_and_masked_value():
    field = debug_trace.decode_hex("nivona", "application", "485200d700030002", variant="79x")["fields"][-1]
    assert (field["value"], field["interpretation"], field["unit"]) == (196610, 2, "count")
    assert field["hex"] == "00030002"


@pytest.mark.parametrize(("text", "offset"), [("48 gg", 3), ("48 5", 3), ("48 5z", 4)])
def test_bad_hex_reports_character_offset(text, offset):
    with pytest.raises(ValueError, match=f"offset {offset}"):
        debug_trace.decode_hex("nivona", "application", text)


def test_pure_decode_fragments_unknown_transport_and_limits():
    client = MelittaBleClient("00:00:00:00:00:00")
    client._write_ble = AsyncMock()
    ring = debug_trace.TraceBuffer()
    client.set_debug_trace(ring)
    for layer, raw, status in [
        ("application", "4852026d00", "incomplete"),
        ("application", "58cafe", "unknown"),
        ("transport", "5348", "incomplete"),
        ("transport", "5341be45", "complete"),
    ]:
        result = debug_trace.decode_hex("melitta", layer, raw)
        assert result["status"] == status
        assert "".join(f["hex"] for f in result["fields"]) == raw
    for layer, raw in [("application", "4855deadbeef"), ("transport", "534855deadbeef45")]:
        assert debug_trace.decode_hex("melitta", layer, raw)["fields"] == []
    with pytest.raises(ValueError):
        debug_trace.decode_hex("melitta", "application", "00" * 257)
    client._write_ble.assert_not_awaited()
    assert not client._protocol._recv_buffer
    assert ring.snapshot()["rows"] == []


@pytest.mark.parametrize(
    ("brand", "register", "variant"), [("nivona", 621, "778"), ("melitta", 11, "barista_ts")]
)
async def test_real_request_notification_path_and_overflow(brand, register, variant):
    profile = get_profile(brand)
    client = MelittaBleClient("00:00:00:00:00:00", brand=profile)
    caps = (
        profile.capabilities_for_dis_model({"model": "NICR 778"})
        if brand == "nivona"
        else profile.capabilities_for(variant)
    )
    client._capabilities = caps
    ring = debug_trace.TraceBuffer(capacity=3)
    client.set_debug_trace(ring)
    protocol = client._protocol
    payload = register.to_bytes(2, "big") + b"\x00\x00\x00\x01"
    packet = bytearray(protocol.build_frame("HR", payload))
    during_write = []

    async def write(_chunk):
        during_write.append(ring.snapshot()["rows"])
        asyncio.get_running_loop().call_soon(client._on_notification, 0, packet)

    assert await protocol.read_numerical(write, register) == 1
    assert during_write == [[]]
    first, response = ring.snapshot()["rows"]
    assert [first["direction"], response["direction"]] == ["tx", "rx"]
    assert response["hex"] == (b"HR" + payload).hex()
    assert (response["profile"], response["variant"], response["layer"]) == (brand, variant, "application")
    assert response["correlation"] == "possible_response"
    for _ in range(2):
        client._on_notification(0, packet)
    snapshot = ring.snapshot()
    assert [r["seq"] for r in snapshot["rows"]] == [2, 3, 4]
    assert snapshot["dropped"] == 1
    assert snapshot["rows"][-1]["correlation"] == "unsolicited_or_late"
    exported = ring.export([3])
    assert [r["seq"] for r in exported["rows"]] == [3]
    imported = debug_trace.import_trace(json.dumps(exported))
    assert imported["rows"][0]["decoded"]["fields"][-1]["value"] == 1
    client.set_debug_trace(None)
    client._on_notification(0, packet)
    assert ring.snapshot() == snapshot


def test_unclassified_and_sensitive_bytes_never_enter_ring_or_export():
    client = MelittaBleClient("12:34:56:78:9A:BC")
    ring = debug_trace.TraceBuffer()
    client.set_debug_trace(ring)
    payload = b"PRIVATE"
    for command in ("HU", "HA", "HL", "ZZ", "HX", "HR"):
        client._protocol._dispatch_frame(command, payload)
    client._protocol._dispatch_frame("HR", b"\x7f\xeePASS")
    client._protocol._dispatch_frame("HX", bytes(8))
    assert [r["operation"] for r in ring.snapshot()["rows"]] == ["HX"]
    exported = json.dumps(ring.export([1]))
    for sensitive in [payload.hex(), "PRIVATE", "12:34", "50415353"]:
        assert sensitive not in exported


def test_import_validates_version_shape_size_and_removes_untrusted_metadata():
    client = MelittaBleClient("00:00:00:00:00:00")
    ring = debug_trace.TraceBuffer()
    client.set_debug_trace(ring)
    client._protocol._dispatch_frame("HX", bytes(8))
    export = ring.export([1])
    row = export["rows"][0]
    row["nested"] = {"secret": "SENSITIVE"}
    result = debug_trace.import_trace(json.dumps(export))
    assert "SENSITIVE" not in json.dumps(result)
    for patch in [
        {"version": 2},
        {"rows": [row] * 201},
        {"rows": [{**row, "hex": "4855deadbeef"}]},
        {"rows": [None]},
        {"rows": [{**row, "timestamp": float("inf")}]},
    ]:
        with pytest.raises(ValueError):
            debug_trace.import_trace(json.dumps({**export, **patch}))
    with pytest.raises(ValueError):
        debug_trace.import_trace(" " * (256 * 1024 + 1))


def test_hi_only_exports_known_capability_without_reconstructed_bytes():
    client = MelittaBleClient("00:00:00:00:00:00")
    ring = debug_trace.TraceBuffer()
    client.set_debug_trace(ring)
    client._protocol._dispatch_frame("HI", b"\x83SENSITIVE")
    (row,) = ring.snapshot()["rows"]
    assert (row["layer"], row["operation"], row["value"]) == ("parsed", "image_transfer", True)
    assert row["length"] is None and row["hex"] is None
    export = ring.export([1])
    assert b"SENSITIVE".hex() not in json.dumps(export)
    (imported,) = debug_trace.import_trace(json.dumps(export))["rows"]
    assert imported == row
    forged = {**export, "rows": [{**row, "value": "SENSITIVE"}]}
    with pytest.raises(ValueError):
        debug_trace.import_trace(json.dumps(forged))


async def test_typed_write_trace_omits_session_envelope_and_keeps_ack_separate():
    client = MelittaBleClient("00:00:00:00:00:00")
    ring = debug_trace.TraceBuffer()
    client.set_debug_trace(ring)
    protocol = client._protocol
    protocol._key_prefix = bytes.fromhex("feed")
    transport = []

    async def write(chunk):
        transport.append(chunk)
        client._on_notification(0, bytearray.fromhex("53 41 be 45"))

    assert await protocol.write_numerical(write, 11, 3)
    rows = ring.snapshot()["rows"]
    assert [(r["direction"], r["hex"]) for r in rows] == [("rx", "41"), ("tx", "4857000b00000003")]
    assert rows[0]["correlation"] == "possible_response"
    exported = json.dumps(ring.export([1, 2]))
    assert transport[0].hex() not in exported and "feed" not in exported


def test_timer_decode_with_unknown_firmware_keeps_ambiguous_value_raw():
    field = debug_trace.decode_hex("melitta", "application", "4852000d00000005")["fields"][-1]
    assert field["value"] == 5
    assert field["interpretation"] is None


def test_opaque_transport_exposes_outer_command_and_offsets_only():
    result = debug_trace.decode_hex("melitta", "transport", "53 48 58 01 02 03 04 05 06 07 08 ff 45")
    assert result["status"] == "opaque"
    assert [(f["name"], f["offset"], f["length"]) for f in result["fields"]] == [
        ("start", 0, 1),
        ("command", 1, 2),
        ("encrypted_body", 3, 9),
        ("end", 12, 1),
    ]
    assert result["fields"][2]["value"] is None
    short = debug_trace.decode_hex("melitta", "transport", "53 48 58 01 45", direction="rx")
    assert short["status"] == "incomplete"


@pytest.mark.parametrize("outcome", ["guard", "transport_failure", "read_failure", "session_change"])
async def test_failed_or_out_of_session_submission_does_not_claim_tx(outcome):
    client = MelittaBleClient("00:00:00:00:00:00")
    original = debug_trace.TraceBuffer()
    replacement = debug_trace.TraceBuffer()
    client.set_debug_trace(original)

    async def write(_chunk):
        if outcome == "session_change":
            client.set_debug_trace(replacement)
            client._on_notification(0, bytearray.fromhex("53 41 be 45"))
            return
        if outcome == "guard":
            raise CommandAborted("Guard failed at transport")
        raise OSError("Transport refused the write")

    protocol = client._protocol
    if outcome == "read_failure":
        with pytest.raises(OSError):
            await protocol.read_numerical(write, 11)
    elif outcome == "transport_failure":
        with pytest.raises(OSError):
            await protocol.write_numerical(write, 11, 3)
    else:
        assert await protocol.write_numerical(write, 11, 3) is (outcome == "session_change")
    assert original.snapshot()["rows"] == []
    assert all(r["direction"] != "tx" for r in replacement.snapshot()["rows"])


def test_960_decoder_variant_keeps_model_specific_process():
    from custom_components.melitta_barista.brands import get_profile
    caps = get_profile("nivona").capabilities_for_dis_model({"model": "NICR 960"})
    assert debug_trace.decoder_catalog("nivona", caps)["variant"] == "960"
    for variant, expected in (("960", "CLEANING"), ("900-light", None)):
        fields = debug_trace.decode_hex("nivona", "application", "4858000e000000000000", variant=variant)["fields"]
        assert fields[1].get("interpretation") == expected
