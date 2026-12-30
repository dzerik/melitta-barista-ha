"""Family-specific HX decoding and guarded HY transmission regressions."""

import asyncio
import struct
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.brands import get_profile
from custom_components.melitta_barista.button import MelittaCancelButton, MelittaConfirmPromptButton
from custom_components.melitta_barista.binary_sensor import MelittaAwaitingConfirmationBinarySensor
from custom_components.melitta_barista.const import MachineProcess, Manipulation, SubProcess
from custom_components.melitta_barista.lifecycle import (
    EVENT_BREW_CANCELLED,
    EVENT_BREW_FINISHED,
    EVENT_BREW_STARTED,
    EVENT_MAINTENANCE_FINISHED,
    LifecycleDetector,
)
from custom_components.melitta_barista.sensor import (
    MelittaActionRequiredSensor,
    MelittaActivitySensor,
    MelittaProgressSensor,
    MelittaStateSensor,
)
from custom_components.melitta_barista.ui_contract import build_status_tokens
from custom_components.melitta_barista.panel_api import _build_status_payload
from tests import MOCK_ADDRESS


def _client(model, *, auto=False, brand="nivona", ack=True):
    client = MelittaBleClient(MOCK_ADDRESS, brand=get_profile(brand), auto_confirm_prompts=auto)
    if brand == "nivona":
        client._capabilities = client.brand.capabilities_for_model(f"{model}000000000000")
        caps = client._capabilities
        client._protocol.set_family(caps.family_key, status_profile_key=caps.status_profile_key)
    client._connected = True
    client._client = MagicMock(is_connected=True)
    client._protocol.set_status_callback(client._on_status)
    packets = []

    async def write(characteristic, packet, *, response):
        packets.append(packet)
        if ack:
            client._protocol._dispatch_frame("A", b"")

    client._client.write_gatt_char = write
    return client, packets


def _hx(client, process=8, message=0, sub=0, progress=0):
    client._protocol._dispatch_frame("HX", struct.pack(">hhhh", process, sub, message, progress))
    return client.status


@pytest.mark.parametrize("model,process,message,semantic", [
    ("970", 8, 11, "recipe_not_valid"),
    ("795", 8, 20, "wait"),
    ("795", 8, 40, "process_aborted"),
    ("8103", 3, 254, "process_aborted"),
    ("8107", 3, 255, "recipe_not_valid"),
    ("756", 8, 11, "other"),
    ("756", 8, 16, "wait"),
    ("030", 8, 20, "unknown"),
    ("970", 8, 256, "unknown"),
    ("970", 8, -1, "unknown"),
    ("660", 8, 11, "unknown"),
    ("930", 8, 20, "unknown"),
])
async def test_messages_block_brew_and_all_confirmation_paths(model, process, message, semantic):
    """Errors, waits and unrecognized messages must never become soft prompts."""
    client, packets = _client(model, auto=True)
    status = _hx(client, process, message)
    assert not status.is_ready
    assert not status.is_ready_for_brew((11, 20))
    assert not client._is_brew_ready()
    assert not await client.brew_nivona(0)
    assert not await client.confirm_prompt()
    await asyncio.sleep(0)
    assert packets == []
    assert status.raw_process == process
    assert status.raw_message == message
    assert status.message_key == semantic
    assert status.manipulation == Manipulation.NONE
    assert not build_status_tokens(status, True)["awaiting_confirmation"]


@pytest.mark.parametrize("model,message,manip", [
    ("756", 7, Manipulation.FILL_POWDER),
    ("795", 5, Manipulation.FILL_POWDER),
    ("970", 5, Manipulation.CLOSE_POWDER_LID),
    ("030", 5, Manipulation.CLOSE_POWDER_LID),
    ("8103", 5, Manipulation.FILL_POWDER),
    ("756", 1, Manipulation.BU_REMOVED),
    ("970", 2, Manipulation.TRAYS_MISSING),
    ("795", 3, Manipulation.EMPTY_TRAYS),
    ("030", 4, Manipulation.FILL_WATER),
])
async def test_physical_interventions_are_mapped_without_hy(model, message, manip):
    """A physical intervention remains visible but cannot be acknowledged remotely."""
    client, packets = _client(model, auto=True)
    status = _hx(client, 3 if model.startswith("81") else 8, message)
    assert status.manipulation == manip
    assert not status.is_ready_for_brew(tuple(range(256)))
    assert not MelittaConfirmPromptButton(client, MagicMock(), "Nivona").available
    sensor = MelittaAwaitingConfirmationBinarySensor(client, MagicMock(), "Nivona")
    assert not sensor.is_on
    assert not build_status_tokens(status, True)["awaiting_confirmation"]
    assert not await client.confirm_prompt()
    await asyncio.sleep(0)
    assert packets == []


@pytest.mark.parametrize("model,sub,want", [
    ("8103", 4, SubProcess.STEAM), ("8107", 8, SubProcess.WATER),
    ("8103", 3, None), ("795", 1, None),
    ("970", 3, SubProcess.STEAM), ("756", 4, SubProcess.WATER),
])
def test_subprocess_codes_follow_family(model, sub, want):
    client, _ = _client(model)
    status = _hx(client, 4 if model.startswith("81") else 11, sub=sub)
    assert status.sub_process == want
    assert status.raw_sub_process == sub


@pytest.mark.parametrize("model", ["756", "970"])
@pytest.mark.parametrize("auto", [False, True])
async def test_recognized_rinse_prompt_can_send_exact_hy(model, auto):
    """Only an eligible prompt gets HY, once while the same prompt persists."""
    client, packets = _client(model, auto=auto)
    status = _hx(client, message=20)
    assert status.manipulation == Manipulation.FLUSH_REQUIRED
    assert not status.is_ready_for_brew((20,))
    assert MelittaConfirmPromptButton(client, MagicMock(), "Nivona").available
    assert build_status_tokens(status, True)["awaiting_confirmation"]
    if auto:
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        _hx(client, message=20)
        await asyncio.sleep(0)
    else:
        assert packets == []
        assert await client.confirm_prompt()
    assert packets == [client._protocol.build_frame("HY", b"\0\0\0\0")]


async def test_no_hy_before_first_nivona_status_or_without_capabilities():
    client, packets = _client("970")
    assert not await client.confirm_prompt()
    _hx(client, message=20)
    client._capabilities = None
    assert not await client.confirm_prompt()
    assert packets == []


@pytest.mark.parametrize("auto", [False, True])
@pytest.mark.parametrize("reappear", [False, True])
async def test_queued_hy_does_not_confirm_changed_or_reappeared_prompt(auto, reappear):
    """A queued confirmation belongs to one appearance, even if the code repeats."""
    client, packets = _client("970", auto=auto)
    await client._protocol._lock.acquire()
    _hx(client, message=20)
    task = None if auto else asyncio.create_task(client.confirm_prompt())
    await asyncio.sleep(0)
    _hx(client, message=0)
    if reappear:
        # Do not schedule a new auto action: test only the old queued action.
        client.set_auto_confirm_prompts(False)
        _hx(client, message=20)
    client._protocol._lock.release()
    if task:
        assert not await task
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert packets == []


async def test_repeated_identical_hx_does_not_cancel_queued_confirmation():
    client, packets = _client("970")
    await client._protocol._lock.acquire()
    _hx(client, message=20)
    task = asyncio.create_task(client.confirm_prompt())
    await asyncio.sleep(0)
    _hx(client, message=20, progress=1)
    client._protocol._lock.release()
    assert await task
    assert len(packets) == 1


async def test_retry_rechecks_prompt_after_first_unacknowledged_hy():
    client, packets = _client("970", ack=False)
    client._protocol._frame_timeout = 0.001
    _hx(client, message=20)
    first_write = asyncio.Event()
    original = client._write_ble

    async def write(packet, **kwargs):
        await original(packet, **kwargs)
        _hx(client, message=0)
        first_write.set()

    client._write_ble = write
    task = asyncio.create_task(client.confirm_prompt())
    await first_write.wait()
    assert not await task
    assert len(packets) == 1
    assert client._protocol._ack_future is None


async def test_melitta_confirmation_and_decoding_remain_compatible():
    client, packets = _client(None, brand="melitta")
    assert await client.confirm_prompt()
    status = _hx(client, process=2, message=11, sub=4)
    assert status.manipulation == Manipulation.MOVE_CUP_TO_FROTHER
    assert status.sub_process == SubProcess.WATER
    assert await client.confirm_prompt()
    assert len(packets) == 2


async def test_9101_does_not_inherit_810x_message_or_subprocess_map():
    client, packets = _client("9101", auto=True)
    status = _hx(client, 3, message=5, sub=4)
    assert status.manipulation == Manipulation.CLOSE_POWDER_LID
    assert status.sub_process is None
    assert not status.is_ready_for_brew()
    assert not await client.confirm_prompt()
    assert packets == []


async def test_hy_requires_status_from_current_connection():
    client, packets = _client("970")
    _hx(client, message=20)
    writer = client._client.write_gatt_char
    client._client = MagicMock(is_connected=True, write_gatt_char=writer)
    assert not await client.confirm_prompt()
    assert packets == []
    _hx(client, message=20)
    assert await client.confirm_prompt()


async def test_disabling_auto_confirm_cancels_queued_automatic_hy():
    client, packets = _client("970", auto=True)
    await client._protocol._lock.acquire()
    _hx(client, message=20)
    await asyncio.sleep(0)
    client.set_auto_confirm_prompts(False)
    client._protocol._lock.release()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert packets == []


async def test_progress_and_process_change_do_not_repeat_same_active_prompt():
    client, packets = _client("970", auto=True)
    _hx(client, message=20)
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    _hx(client, process=11, message=20, progress=10)
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert len(packets) == 1


async def test_cleared_prompt_does_not_pass_the_final_ble_write_lock():
    client, packets = _client("970")
    await client._write_lock.acquire()
    _hx(client, message=20)
    task = asyncio.create_task(client.confirm_prompt())
    await asyncio.sleep(0)
    assert client._protocol._ack_future is not None
    _hx(client, message=0)
    client._write_lock.release()
    assert not await task
    assert packets == []
    assert client._protocol._ack_future is None


async def test_off_on_does_not_revive_the_previous_automatic_request():
    client, packets = _client("970", auto=True)
    await client._protocol._lock.acquire()
    _hx(client, message=20)
    await asyncio.sleep(0)
    client.set_auto_confirm_prompts(False)
    client.set_auto_confirm_prompts(True)
    _hx(client, message=20)
    client._protocol._lock.release()
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert len(packets) == 1


@pytest.mark.parametrize("model,ready", [
    ("756", 8), ("795", 8), ("970", 8), ("030", 8),
    ("040", 8), ("8101", 3), ("8107", 3), ("660", 8), ("930", 8),
])
def test_zero_message_retains_basic_ready_decoding(model, ready):
    client, _ = _client(model)
    status = _hx(client, ready)
    assert status.is_ready
    assert client._is_brew_ready()


async def test_unknown_process_and_short_hx_cannot_be_confirmed():
    client, packets = _client("970", auto=True)
    status = _hx(client, process=123, message=20)
    assert not status.is_ready
    assert not await client.confirm_prompt()
    client._protocol._dispatch_frame("HX", b"\0\10")
    assert not client.status.is_ready
    assert not await client.confirm_prompt()
    await asyncio.sleep(0)
    assert packets == []


@pytest.mark.parametrize("family", [None, "unrecognized"])
def test_unknown_family_cannot_infer_ready_from_a_numeric_coincidence(family):
    status = get_profile("nivona").parse_status(family, struct.pack(">hhhh", 8, 0, 0, 0))
    assert not status.is_ready
    assert status.process is None


@pytest.mark.parametrize(("message", "manipulation", "key", "label"), [
    (2, Manipulation.TRAYS_MISSING, "trays_missing", "Trays Missing"),
    (3, Manipulation.EMPTY_TRAYS, "empty_trays", "Empty Trays"),
    (4, Manipulation.FILL_WATER, "fill_water", "Fill Water"),
])
async def test_nicr660_physical_prompt_updates_action_required(message, manipulation, key, label):
    client, packets = _client("660", auto=True)
    sensor = MelittaActionRequiredSensor(client, MagicMock(), "Nivona")

    status = _hx(client, message=message)

    assert sensor.native_value == label
    assert status.raw_process == 8
    assert status.raw_message == message
    assert status.message_key == key
    assert status.manipulation == manipulation
    assert status.brew_blocked
    assert not status.is_ready_for_brew((manipulation.value,))
    assert not build_status_tokens(status, True)["awaiting_confirmation"]
    assert not await client.confirm_prompt()
    await asyncio.sleep(0)
    assert packets == []

    _hx(client)
    assert sensor.native_value == "None"


@pytest.mark.parametrize(("model", "message"), [("660", 1), ("670", 3), ("930", 2), ("930", 4)])
def test_nicr660_prompt_codes_do_not_guess_unverified_meanings(model, message):
    client, _ = _client(model)

    status = _hx(client, message=message)

    assert status.raw_message == message
    assert status.message_key == "unknown"
    assert status.manipulation == Manipulation.NONE
    assert status.brew_blocked


def test_ef698_americano_water_phase_preserves_whole_drink_progress():
    client, _ = _client("960")
    sensor = MelittaProgressSensor(client, MagicMock(), "Nivona")

    for sub, progress, expected in (
        (1, 0, SubProcess.GRINDING),
        (2, 48, SubProcess.COFFEE),
        (8, 49, SubProcess.WATER),
        (8, 100, SubProcess.WATER),
    ):
        status = _hx(client, process=11, sub=sub, progress=progress)
        assert status.process == MachineProcess.PRODUCT
        assert status.sub_process == expected
        assert status.raw_sub_process == sub
        assert status.progress == status.raw_progress == progress == sensor.native_value

    other_client, _ = _client("756")
    assert _hx(other_client, process=11, sub=8).sub_process is None


async def test_nicr795_reports_frother_rinse_and_observed_completion():
    client, packets = _client("795", auto=True)
    state_sensor = MelittaStateSensor(client, MagicMock(), "Nivona")
    activity_sensor = MelittaActivitySensor(client, MagicMock(), "Nivona")
    progress_sensor = MelittaProgressSensor(client, MagicMock(), "Nivona")
    detector = LifecycleDetector()

    assert not detector.feed(_hx(client), now=0)
    for now, progress in ((5, 0), (10, 98), (55, 1000)):
        status = _hx(client, process=13, progress=progress)
        assert status.process == MachineProcess.EASY_CLEAN
        assert status.raw_process == 13
        assert status.raw_progress == progress
        assert status.progress == progress // 10
        assert state_sensor.native_value == "Frother Rinse"
        assert activity_sensor.native_value == "Frother Rinse"
        assert progress_sensor.native_value == progress // 10
        assert not status.is_ready_for_brew()
        assert not status.is_brewing
        assert not detector.feed(status, now=now)

    events = detector.feed(_hx(client), now=60)
    assert len(events) == 1
    assert events[0].type == EVENT_MAINTENANCE_FINISHED
    assert events[0].payload == {"process": "EASY_CLEAN", "duration_s": 55}
    assert not detector.feed(_hx(client), now=65)
    assert not await client.confirm_prompt()
    await asyncio.sleep(0)
    assert packets == []


@pytest.mark.parametrize(("samples", "final_message"), [
    ([0, 47, 95, 142, 197, 306, 435, 591, 744, 921], 3),
    ([0, 112, 227, 265, 309, 353, 394, 476, 574, 690, 806, 942], 0),
])
def test_reported_795_rinse_completes_once_between_polls(samples, final_message):
    client, _ = _client("795")
    detector = LifecycleDetector()
    detector.feed(_hx(client), now=0)
    for i, raw in enumerate(samples, 1):
        assert not detector.feed(_hx(client, process=13, progress=raw), now=5*i)
    ready = _hx(client, message=final_message)
    events = detector.feed(ready, now=5*(len(samples)+1))
    assert [e.payload["process"] for e in events if e.type == EVENT_MAINTENANCE_FINISHED] == ["EASY_CLEAN"]
    assert ready.is_ready_for_brew() == (final_message == 0)
    assert not detector.feed(ready, now=5*(len(samples)+2))


@pytest.mark.parametrize(("initial_ready", "frames", "disconnect", "final_message"), [
    (True, [(13, 500, 0)], False, 0),
    (True, [(13, 0, 0), (13, 920, 0)], False, 3),
    (True, [(13, 942, 0)], False, 0),
    (True, [(13, 0, 0), (13, 942, 0)], False, 40),
    (True, [(13, 0, 0), (13, 1001, 0)], False, 0),
    (True, [(13, 0, 0), (13, 1000, 40)], False, 0),
    (True, [(13, 0, 0), (13, 1000, 0), (13, 1000, 40)], False, 0),
    (True, [(13, 0, 0), (13, 1000, 0), (99, 0, 0)], False, 0),
    (True, [(13, 0, 0), (13, 1000, 0), (13, 500, 0)], False, 0),
    (True, [(13, 503, 0), (13, 502, 0), (13, 1000, 0)], False, 0),
    (True, [(13, 0, 0), (13, 1000, 0)], False, 20),
    (True, [(13, 0, 0), (13, 1000, 0)], True, 0),
    (True, [(13, 1000, 0)], False, 0),
    (True, [(99, 0, 0), (13, 500, 0), (13, 1000, 0)], False, 0),
    (True, [(8, 0, 40), (13, 500, 0), (13, 1000, 0)], False, 0),
    (False, [(13, 0, 0), (13, 900, 0), (13, 1000, 0)], False, 0),
])
def test_nicr795_does_not_report_unobserved_rinse_completion(
    initial_ready, frames, disconnect, final_message,
):
    client, _ = _client("795")
    detector = LifecycleDetector()
    if initial_ready:
        assert not detector.feed(_hx(client), now=0)

    for now, (process, progress, message) in enumerate(frames, start=1):
        status = _hx(client, process=process, progress=progress, message=message)
        assert all(
            event.type != EVENT_MAINTENANCE_FINISHED
            for event in detector.feed(status, now=now)
        )
    if disconnect:
        detector.reset()
    assert all(
        event.type != EVENT_MAINTENANCE_FINISHED
        for event in detector.feed(_hx(client, message=final_message), now=10)
    )


@pytest.mark.parametrize("model", ["660", "756", "796", "960", "930"])
@pytest.mark.parametrize("process", [13, 14, 15, 16])
def test_nicr795_care_mapping_does_not_spread_to_other_models(model, process):
    client, _ = _client(model)

    status = _hx(client, process=process, progress=1000)

    if process == 14 and model in ("660", "960"):
        assert status.process == MachineProcess.CLEANING
        assert status.maintenance_observed_only
    else:
        assert status.process is None
    assert status.raw_process == process
    assert status.progress == 1000


@pytest.mark.parametrize(("wire", "process", "label", "samples"), [
    (14, MachineProcess.CLEANING, "Brewing Unit Cleaning", [
        (1, 0), (0, 0), (0, 4), (20, 0), (945, 0), (0, 0), (0, 0),
        (3, 0), (1000, 0), (1000, 0),
    ]),
    (15, MachineProcess.INTENSIVE_CLEAN, "Frother Cleaning", [
        (0, 0), (0, 4), (0, 0), (1, 0), (938, 0), (0, 0), (37, 0),
        (969, 0), (1000, 0), (1000, 0),
    ]),
    (16, MachineProcess.DESCALING, "Descaling", [
        (0, 0), (17, 0), (1000, 0), (1000, 0), (6, 0), (1000, 0), (1000, 0),
    ]),
])
async def test_nicr795_two_phase_care_trace(wire, process, label, samples):
    client, writes = _client("795", auto=True)
    state = MelittaStateSensor(client, MagicMock(), "Nivona")
    activity = MelittaActivitySensor(client, MagicMock(), "Nivona")
    progress = MelittaProgressSensor(client, MagicMock(), "Nivona")
    action = MelittaActionRequiredSensor(client, MagicMock(), "Nivona")
    detector = LifecycleDetector()
    detector.feed(_hx(client), now=0)

    for now, (raw, message) in enumerate(samples, 1):
        status = _hx(client, process=wire, progress=raw, message=message)
        assert status.process == process
        assert status.raw_progress == raw
        assert state.native_value == activity.native_value == label
        assert progress.native_value == raw // 10
        assert bool(status.manipulation) == bool(message)
        if message:
            assert action.native_value == "Fill Water"
            assert not await client.confirm_prompt()
        assert not status.is_ready_for_brew()
        assert not any(e.type == EVENT_MAINTENANCE_FINISHED for e in detector.feed(status, now=now))
    if wire == 16:
        assert not detector.feed(_hx(client, process=99), now=now + 1)

    events = detector.feed(_hx(client), now=2000)
    assert [(e.type, e.payload) for e in events] == [
        (EVENT_MAINTENANCE_FINISHED, {"process": process.name, "duration_s": 1999}),
    ]
    assert not detector.feed(_hx(client), now=2005)
    await asyncio.sleep(0)
    assert not writes


@pytest.mark.parametrize(("frames", "disconnect"), [
    ([(14, 1, 0), (14, 0, 0), (14, 1000, 0)], False),
    ([(14, 0, 0), (14, 501, 0), (14, 499, 0), (14, 1000, 0)], False),
    ([(15, 0, 0), (15, 1000, 0), (15, 0, 0), (15, 969, 0)], False),
    ([(16, 0, 0), (16, 1000, 0), (99, 0, 0)], False),
    ([(16, 0, 0), (16, 1000, 0), (16, 0, 0), (16, 1000, 40)], False),
    ([(16, 0, 0), (16, 1000, 0), (16, 0, 0), (16, 1000, 0), (77, 0, 0)], False),
    ([(16, 0, 0), (16, 1000, 0), (16, 0, 0), (16, 1000, 0), (8, 0, 40)], False),
    ([(16, 0, 0), (16, 1000, 0), (16, 0, 0), (16, 1000, 0), (99, 0, 0)], True),
    ([(15, 0, 0), (15, 938, 0), (15, 0, 0), (15, 1000, 0), (99, 0, 0)], False),
    ([(14, 0, 0), (14, 945, 0), (14, 0, 0), (15, 1000, 0)], False),
])
def test_interrupted_two_phase_care_does_not_finish(frames, disconnect):
    client, _ = _client("795")
    detector = LifecycleDetector()
    detector.feed(_hx(client), now=0)
    for now, (process, raw, message) in enumerate(frames, 1):
        status = _hx(client, process=process, progress=raw, message=message)
        assert all(e.type != EVENT_MAINTENANCE_FINISHED for e in detector.feed(status, now=now))
    if disconnect:
        detector.reset()
    assert all(e.type != EVENT_MAINTENANCE_FINISHED for e in detector.feed(_hx(client), now=100))


@pytest.mark.parametrize("hl_available", [True, False], ids=["serial-from-HL", "serial-from-DIS"])
async def test_nivo8112_observed_ready_reaches_ha_without_command_capabilities(monkeypatch, hl_available):
    client = MelittaBleClient(MOCK_ADDRESS, brand=get_profile("nivona"))
    serial = "81121040000000000"
    monkeypatch.setattr(client, "_try_connect_and_handshake", AsyncMock(return_value=True))
    monkeypatch.setattr(client, "_read_dis_service", AsyncMock())
    monkeypatch.setattr(client, "_read_optional_identity", AsyncMock())
    monkeypatch.setattr(client, "_load_post_connect_data", AsyncMock())
    monkeypatch.setattr(client._protocol, "read_version", AsyncMock(return_value="1040G017B17"))
    monkeypatch.setattr(client._protocol, "read_serial", AsyncMock(return_value=serial if hl_available else None))
    client._dis_info = {"model": "EF-BTLE", "serial": serial}
    assert await client._connect_impl()
    await client._post_connect_task
    assert client.capabilities is None
    assert client._resolve_capabilities() is None

    client._protocol.set_status_callback(client._on_status)
    sensor = MelittaStateSensor(client, MagicMock(), "Nivona")
    client._protocol._dispatch_frame("HX", bytes.fromhex("0003000000000000"))
    assert sensor.native_value == "Ready"
    assert client.status.status_profile_key == "ef1040"
    assert not client._is_brew_ready()
    assert not client.status.prompt_confirmable


@pytest.mark.parametrize(("model", "profile", "status_only"), [
    ("8101", "ef1040", False), ("8103", "ef1040", False), ("8107", "ef1040", False),
    ("8112", "ef1040", True), ("8111", "ef1040-nitro", True), ("8113", "ef1040-nitro", True),
    ("8115", "ef1040-nitro", True), ("8117", "ef1040-nitro", True), ("8141", "ef1187", True),
])
async def test_nivo8_replays_8112_cycle_in_state_activity_and_events(model, profile, status_only):
    client = MelittaBleClient(MOCK_ADDRESS, brand=get_profile("nivona"))
    client._serial = f"{model}1040000000000"
    caps, observer = client._resolve_identity()
    assert (caps is None) == status_only
    assert (observer if status_only else caps.status_profile_key) == profile
    client._capabilities = caps
    client._protocol.set_family(caps.family_key if caps else None, status_profile_key=profile)
    client._protocol.set_status_callback(client._on_status)
    state = MelittaStateSensor(client, MagicMock(), "Nivona")
    activity = MelittaActivitySensor(client, MagicMock(), "Nivona")
    detector = LifecycleDetector()
    # Consecutive runs in the 200-frame HX recording from issue #90.
    runs = [
        (134, 3, 0, 0, "Ready", "Idle"),
        (1, 99, 0, 0, "Busy", "Busy"), (1, 99, 0, 2, "Busy", "Busy"),
        (27, 99, 0, 0, "Busy", "Busy"),
        (8, 5, 0, 0, "Brewing Unit Rinse", "Brewing Unit Rinse"),
        (19, 3, 0, 0, "Ready", "Idle"),
        (3, 4, 1, 0, "Brewing", "Grinding"), (4, 4, 2, 0, "Brewing", "Extracting"),
        (2, 4, 0, 0, "Brewing", "Brewing"), (1, 3, 0, 0, "Ready", "Idle"),
    ]
    edges = []
    sample = 0
    for length, process, sub, msg, state_label, activity_label in runs:
        for _ in range(length):
            sample += 1
            status = _hx(client, process, message=msg, sub=sub)
            assert state.native_value == state_label
            assert activity.native_value == activity_label
            assert status.manipulation == (Manipulation.TRAYS_MISSING if msg else Manipulation.NONE)
            assert status.is_ready_for_brew() == (not status_only and process == 3)
            assert not status.is_frother_rinse and not status.prompt_confirmable
            if process == 5:
                assert _build_status_payload(client)["status"]["process_label_key"] == "status.activity.BREW_UNIT_RINSE"
            edges.extend((sample, e.type) for e in detector.feed(status, now=sample * 5)
                         if e.type in (EVENT_BREW_STARTED, EVENT_BREW_FINISHED))
    assert edges == [(191, EVENT_BREW_STARTED), (200, EVENT_BREW_FINISHED)]

    aborted = 40 if model == "8141" else 254
    other_abort_code = 254 if model == "8141" else 40
    for msg, key in [(aborted, "process_aborted"), (other_abort_code, "unknown")]:
        start = _hx(client, 4, message=msg)
        assert start.message_key == key
        assert [e.type for e in detector.feed(start)] == [EVENT_BREW_STARTED]
        terminal = detector.feed(_hx(client, 3))
        assert [e.type for e in terminal] == [EVENT_BREW_CANCELLED if msg == aborted else EVENT_BREW_FINISHED]
    assert _hx(client, 123, sub=2).process is None
    assert client.status.sub_process is None
    assert _hx(client, 99, sub=2).sub_process is None


@pytest.mark.parametrize(("candidate", "profile"), [
    ("NIVONA-81121040000000000---", "ef1040"), ("81131040000000000", "ef1040-nitro"),
    ("81141040000000000", None), ("1040G017B17", None), ("other-81121040000000000", None),
])
def test_nivo8_status_identity_requires_a_matching_serial(candidate, profile):
    brand = get_profile("nivona")
    assert brand.read_only_status_profile((candidate,)) == profile


def test_exact_dis_model_wins_for_status_only_and_supported_models():
    client = MelittaBleClient(MOCK_ADDRESS, brand=get_profile("nivona"))
    client._serial = "81071040000000000"
    client._dis_info = {"model": "NIVO 8141", "serial": client._serial}
    assert client._resolve_identity() == (None, "ef1187")
    assert client.brand.capabilities_for_model(client._serial, client._dis_info) is None
    client._serial = "81411040000000000"
    client._dis_info = {"model": "NIVO 8107", "serial": client._serial}
    caps, observer = client._resolve_identity()
    assert observer is None and caps.family_key == "8000"


@pytest.mark.parametrize("model", ["660", "960"])
async def test_reported_cleaning_without_end_evidence_is_passive(model):
    client, writes = _client(model, auto=True)
    state = MelittaStateSensor(client, MagicMock(), "Nivona")
    activity = MelittaActivitySensor(client, MagicMock(), "Nivona")
    detector = LifecycleDetector()
    detector.feed(_hx(client), now=0)
    for t in (1, 200, 840):
        status = _hx(client, process=14)
        assert status.process == MachineProcess.CLEANING
        assert state.native_value == activity.native_value == "Brewing Unit Cleaning"
        assert not status.is_ready and not status.prompt_confirmable
        assert status.progress == status.raw_progress == 0
        assert status.maintenance_raw_progress_max is None
        assert status.message_key == "none"
        assert detector.feed(status, now=t) == []
    assert detector.feed(_hx(client), now=846) == []
    await asyncio.sleep(0)
    assert not writes


@pytest.mark.parametrize("model", ["965", "970", "670", "796"])
def test_unobserved_models_keep_the_family_fallback(model):
    client, _ = _client(model)
    for wire in (2, 3, 12, 14, 17, 19, 99):
        assert _hx(client, process=wire).process is None


@pytest.mark.parametrize("samples", [
    [(99, 0, 0), (17, 0, 0), (17, 0, 302), (17, 4, 316), (17, 4, 316),
     (19, 0, 0), (19, 0, 336), (19, 0, 976)],
    [(99, 0, 0), (8, 4, 0), (17, 0, 0), (17, 0, 13), (17, 0, 989)],
])
async def test_795_filter_rinse_is_visible_without_claiming_replacement(samples):
    client, writes = _client("795", auto=True)
    activity = MelittaActivitySensor(client, MagicMock(), "Nivona")
    detector = LifecycleDetector()
    detector.feed(_hx(client), now=0)
    for t, (wire, msg, raw) in enumerate(samples, 1):
        status = _hx(client, process=wire, message=msg, progress=raw)
        assert not status.is_ready and not status.prompt_confirmable
        assert status.raw_process == wire and status.raw_progress == raw
        if wire == 99:
            assert activity.native_value == "Busy"
        if wire in (17, 19):
            assert status.process == MachineProcess.BUSY
            assert activity.native_value == "Filter Rinse"
            assert status.progress == raw // 10
            assert _build_status_payload(client)["status"]["process_label_key"] == "status.activity.FILTER_RINSE"
        if msg == 4:
            assert status.manipulation == Manipulation.FILL_WATER
        events = detector.feed(status, now=t)
        assert all(e.type in ("prompt_raised", "prompt_cleared") for e in events)
    assert not detector.feed(_hx(client), now=400)
    await asyncio.sleep(0)
    assert not writes


@pytest.mark.parametrize("busy_after_cancel", [False, True])
async def test_960_start_rinse_shutdown_and_cancel_trace(busy_after_cancel):
    client, writes = _client("960", auto=True)
    activity = MelittaActivitySensor(client, MagicMock(), "Nivona")
    detector = LifecycleDetector()
    for t, (wire, progress, label) in enumerate([
        (2, 0, "Starting"), (2, 95, "Starting"), (2, 3, "Starting"), (2, 98, "Starting"),
        (8, 0, "Idle"), (12, 0, "Brewing Unit Rinse"), (12, 100, "Brewing Unit Rinse"),
        (8, 0, "Idle"), (99, 0, "Busy"), (8, 0, "Idle"), (3, 0, "Switching Off"),
    ]):
        status = _hx(client, process=wire, progress=progress)
        assert status.progress == progress and activity.native_value == label
        assert not status.prompt_confirmable
        assert not detector.feed(status, now=t)
    detector.feed(_hx(client), now=20)
    water = _hx(client, process=11, sub=8, progress=4)
    assert water.sub_process == SubProcess.WATER
    detector.feed(water, now=21)
    stopped = _hx(client, process=11, message=40, progress=4)
    assert stopped.message_key == "process_aborted"
    assert not detector.feed(stopped, now=22)
    events = []
    if busy_after_cancel:
        events.extend(detector.feed(_hx(client, process=99, message=0, progress=4), now=23))
    events.extend(detector.feed(_hx(client), now=26))
    assert [e.type for e in events] == [EVENT_BREW_CANCELLED]
    await asyncio.sleep(0)
    assert not writes


@pytest.mark.parametrize(("model", "process"), [
    ("660", 14), ("960", 2), ("960", 3), ("960", 12), ("960", 14),
    ("795", 17), ("795", 19), ("795", 99), ("8112", 4), ("8112", 5),
])
async def test_passive_frames_cannot_enable_or_transmit_cancel(model, process):
    if model == "8112":
        client, writes = _client("8101")
        client._capabilities = None
        client._protocol.set_family(None, status_profile_key="ef1040")
    else:
        client, writes = _client(model)
    status = _hx(client, process=process)
    assert status.process is not None
    button = MelittaCancelButton(client, MagicMock(), "Nivona")
    assert not button.available
    await button.async_press()
    assert not await client.cancel_process(status.process)
    assert not await client.cancel_brewing()
    assert not writes


async def test_960_confirmed_hot_water_cancel_remains_available():
    client, writes = _client("960")
    _hx(client, process=11, sub=8, progress=4)
    button = MelittaCancelButton(client, MagicMock(), "Nivona")
    assert button.available
    await button.async_press()
    assert len(writes) == 1
    _hx(client, process=11, message=40, progress=4)
    assert not button.available
