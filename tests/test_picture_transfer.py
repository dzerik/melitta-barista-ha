"""Exercise upload through the production protocol with only GATT simulated."""
import asyncio
import struct
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.brands import get_profile
from custom_components.melitta_barista.picture_image import PictureError


class Display:
    """Collect complete BLE writes and acknowledge them like a ready display."""

    def __init__(self, prefix="9101", fail=None, readback=1):
        client = self.client = MelittaBleClient("AA:BB:CC:DD:EE:FF", brand=get_profile("nivona"))
        caps = client._capabilities = client.brand.capabilities_for_model(prefix + "00000000000000-----")
        client._connected = True
        client._client = SimpleNamespace(is_connected=True, write_gatt_char=self.write)
        self.proto = client._protocol
        self.proto.set_family(caps.family_key, status_profile_key=caps.status_profile_key)
        self.ready = 3 if caps.family_key == "9101" else 8
        self.commands = []
        self.message = 0
        self.remaining = 0
        self.fail = fail
        self.readback = readback

    async def write(self, _char, data, *, response):
        if not self.remaining:
            command = bytes(data[1:3]).decode()
            self.commands.append(command)
            self.remaining = {"HN": 3, "HE": 2}.get(command, 1)
        self.remaining -= 1
        if self.remaining:
            return
        command = self.commands[-1]
        if command == "HX":
            self.proto.on_ble_data(self.proto.build_frame("HX", struct.pack(">hhhh", self.ready, 0, self.message, 0)))
        elif command == "HR":
            self.proto.on_ble_data(self.proto.build_frame("HR", struct.pack(">hi", 124, self.readback)))
        elif command == self.fail:
            self.proto.on_ble_data(b"SN\xb1E")
        else:
            self.proto.on_ble_data(b"SA\xbeE")


@pytest.mark.parametrize("model", ["9101", "9103", "960", "965", "970"])
async def test_picture_delivery(model):
    display = Display(model)
    controller = display.client.pictures
    waits = []

    async def pause(delay):
        waits.append(delay)

    with patch("custom_components.melitta_barista.picture_transfer._pace", pause):
        result = await controller.start(bytes(2533))
    assert result["state"] == "complete"
    assert result["percent"] == 100
    assert display.commands[:52] == ["HX"] + ["HN"] * 51
    assert waits == [0.01] * 40 + [3] + [0.01] * 9
    assert display.commands[52:] == (["HE", "HX", "HW", "HR"] if model.startswith("91") else [])


async def test_refusal_is_bounded_and_aborts_before_activation():
    display = Display(fail="HN")
    result = await display.client.pictures.start(bytes(2533))
    assert result["error"] == "rejected"
    assert display.commands == ["HX", "HN", "HN", "HN"]
    assert not display.client._brew_lock.locked()


async def test_cancel_while_active_rejects_competing_work_and_recovers():
    display = Display()
    controller = display.client.pictures
    paused = asyncio.Event()
    release = asyncio.Event()

    async def pause(_delay):
        paused.set()
        await release.wait()

    with patch("custom_components.melitta_barista.picture_transfer._pace", pause):
        task = controller.start(bytes(2533))
        await paused.wait()
        with pytest.raises(PictureError, match="busy"):
            controller.start(bytes(2533))
        assert not await display.client.poll_status()
        assert not await display.proto.write_numerical(display.client._write_ble, 124, 1)
        controller.cancel()
        release.set()
        assert (await task)["state"] == "cancelled"
    assert display.commands == ["HX", "HN"]
    assert await display.client.poll_status()


async def test_idle_required_before_first_block():
    display = Display()
    display.ready = 4
    result = await display.client.pictures.start(bytes(2533))
    assert result["error"] == "busy"
    assert display.commands == ["HX"]


async def test_readback_failure_is_distinct_from_failed_delivery():
    display = Display(readback=0)
    result = await display.client.pictures.start(bytes(2533))
    assert result["state"] == "failed"
    assert result["error"] == "activation"
    assert result["delivered"]
    assert display.commands.count("HE") == 1


@pytest.mark.parametrize("size", [2533, 2550, 56320, 65536])
def test_split_and_reassemble_without_truncation(size):
    from custom_components.melitta_barista.picture_transfer import image_blocks

    jpeg = bytes(index % 251 for index in range(size))
    parts = list(image_blocks(jpeg))
    assert len(parts) == (size + 50) // 51
    for index, part in enumerate(parts):
        assert len(part) == 53
        assert part[:2] == index.to_bytes(2, "big")
    assert b"".join(part[2:] for part in parts) == jpeg.ljust(len(parts) * 51, b"\x00")


@pytest.mark.parametrize("mode", ["rejected", "timeout", "lost", "session"])
async def test_terminal_failure_never_commits_or_replays(mode):
    display = Display()
    pending = []
    end = b"\xfe\xfe" + bytes(51)

    async def ack(cmd, data, write, **options):
        assert cmd == "HN" and options["retries"] == 1
        pending.append(data)
        if mode == "session":
            display.client._client = SimpleNamespace(is_connected=True)
            return True
        if data == end:
            assert options["timeout"] == 2.5
            if mode == "timeout":
                raise TimeoutError
            return False
        assert options["timeout"] == 7.5
        if mode == "lost":
            raise TimeoutError
        return True

    async def skip(delay):
        pass

    with (patch.object(display.proto, "send_and_wait_ack", ack),
          patch("custom_components.melitta_barista.picture_transfer._pace", skip)):
        result = await display.client.pictures.start(bytes(2533))
    assert result["error"] == {"lost": "timeout", "session": "offline"}.get(mode, mode)
    assert not result["delivered"]
    assert len(pending) == {"lost": 3, "session": 1}.get(mode, 51)
    assert pending.count(end) == int(mode in ("timeout", "rejected"))
    assert display.commands == ["HX"]
    assert not display.client._brew_lock.locked()


async def test_legacy_clear_has_single_data_block_and_no_toggle():
    from custom_components.melitta_barista.const import FeatureFlags
    from custom_components.melitta_barista.picture_image import encode_picture, picture_spec

    display = Display("920")
    display.client._features = FeatureFlags.IMAGE_TRANSFER
    jpeg = encode_picture(None, picture_spec(display.client))
    assert jpeg == b"\x00"
    result = await display.client.pictures.start(jpeg, clear=True)
    assert result["state"] == "complete"
    assert display.commands == ["HX", "HN", "HN"]
    with pytest.raises(PictureError, match="unsupported"):
        await display.client.pictures.set_enabled(True)


def test_display_eligibility_invalidates_contract():
    from custom_components.melitta_barista.const import FeatureFlags
    from custom_components.melitta_barista.ui_contract import (
        build_capabilities_block, compute_contract_fingerprint,
    )

    client = Display().client
    assert build_capabilities_block(client)["flying_picture"]["width"] == 800
    fingerprint = compute_contract_fingerprint(client)
    client._features = FeatureFlags(0)
    assert "flying_picture" not in build_capabilities_block(client)
    assert compute_contract_fingerprint(client) != fingerprint
    assert "flying_picture" not in build_capabilities_block(Display("795").client)


async def test_image_blocks_are_excluded_from_trace_and_status():
    from custom_components.melitta_barista.debug_trace import TraceBuffer

    display = Display()
    display.proto.debug_trace = TraceBuffer()
    display.proto.debug_trace.configure(display.client.capabilities)

    async def skip(delay):
        pass

    with patch("custom_components.melitta_barista.picture_transfer._pace", skip):
        result = await display.client.pictures.start(b"private-data" * 250)
    assert result["state"] == "complete"
    timeline = display.proto.debug_trace.snapshot()
    assert timeline["rows"]
    assert "HN" not in repr(timeline)
    assert b"private-data".hex() not in repr(timeline)
    assert "private-data" not in repr(result)


async def test_busy_or_unloaded_during_transfer_releases_transport():
    display = Display()
    controller = display.client.pictures
    wait = asyncio.Event()

    async def pause(delay):
        wait.set()
        await asyncio.Event().wait()

    async with display.client._brew_lock:
        with pytest.raises(PictureError, match="busy"):
            controller.start(bytes(2533))
    with patch("custom_components.melitta_barista.picture_transfer._pace", pause):
        task = controller.start(bytes(2533))
        await wait.wait()
        await controller.shutdown()
    assert task.cancelled()
    assert controller.status()["state"] == "cancelled"
    assert display.commands == ["HX", "HN"]
    assert await display.client.poll_status()


async def test_upload_explains_fresh_bean_prompt_before_first_block():
    display = Display()
    display.message = 6
    result = await display.client.pictures.start(bytes(2533))
    assert result["error"] == "fill_beans"
    assert display.commands == ["HX"]
