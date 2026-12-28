"""Notification lifetime and multi-part replies after loss of a BLE link."""
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.melitta_barista.ble_client import MelittaBleClient
from custom_components.melitta_barista.protocol import EugsterProtocol


@pytest.mark.parametrize(("command", "size"), [("HC", 66), ("HL", 20), ("HA", 66)])
@pytest.mark.parametrize("copies", [1, 3, 4])
async def test_fragment_fanout_during_read(command, size, copies):
    """Repeated notifications must not corrupt a pending fragmented response."""
    proto = EugsterProtocol(frame_timeout=0.04)
    payload = b"\x00\xcb" + bytes(size - 2)
    chunks = proto.chunk_for_ble(proto.build_frame(command, payload))

    async def write(_data):
        for chunk in chunks:
            for _ in range(copies):
                proto.on_ble_data(chunk)

    data = await proto.send_and_wait_response(command, None, write)
    assert data == payload
    assert proto.on_ble_data(b"SA\xbeE") == [("A", b"")]


async def test_lost_link_releases_retired_client_before_next_connect():
    """Run final backend cleanup after a remote power-off even if is_connected is false."""
    machine = MelittaBleClient("AA:BB:CC:DD:EE:FF")
    machine._auto_reconnect = False
    old = MagicMock(is_connected=False, disconnect=AsyncMock())
    machine._client = old
    machine._on_disconnect(old)

    async def establish(*, pair):
        old.disconnect.assert_awaited_once()
        raise OSError("no machine")

    machine._establish_connection = establish
    assert not await machine._try_connect_and_handshake(pair=False)
    await machine.disconnect()
    old.disconnect.assert_awaited_once()


async def test_new_subscription_invalidates_previous_closure():
    machine = MelittaBleClient("AA:BB:CC:DD:EE:FF")
    link = MagicMock(start_notify=AsyncMock())
    machine._client = link
    for _ in range(3):
        await machine._start_notify(link)
    machine._on_notification = MagicMock()
    for call in link.start_notify.await_args_list:
        call.args[1](1, bytearray(b"packet"))
    machine._on_notification.assert_called_once()
