"""Exercise admin boundaries using real Home Assistant service and WS dispatch."""
import asyncio
from base64 import b64encode
from io import BytesIO
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.setup import async_setup_component
from PIL import Image
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.melitta_barista import picture_api
from custom_components.melitta_barista.const import DOMAIN

from .test_picture_transfer import Display


@pytest.fixture
async def display(hass, tmp_path):
    assert await async_setup_component(hass, "websocket_api", {})
    picture_api.register(hass)
    entry = MockConfigEntry(domain=DOMAIN)
    entry.add_to_hass(hass)
    machine = Display()
    machine.entry = entry
    entry.runtime_data = machine.client
    machine.file = tmp_path / "media" / "test image.png"
    machine.file.parent.mkdir()
    hass.config.media_dirs = {"local": str(machine.file.parent)}
    raw = BytesIO()
    Image.new("RGB", (81, 60), "red").save(raw, "PNG")
    machine.file.write_bytes(raw.getvalue())
    machine.data = b64encode(raw.getvalue()).decode()
    with patch("custom_components.melitta_barista.picture_transfer._pace", new_callable=AsyncMock):
        yield machine
    await machine.client.pictures.shutdown()


async def _call(hass, display, image, user=None):
    await hass.services.async_call(
        DOMAIN, "upload_flying_picture", {"entry_id": display.entry.entry_id, "image": image},
        context=Context(user_id=user.id) if user else None, blocking=True,
    )


async def _ws(ws, display, action, previous=None, **extra):
    if previous:
        extra.update(session=previous["session"], revision=previous["revision"])
    await ws.send_json_auto_id({
        "type": f"{DOMAIN}/flying_picture/{action}", "entry_id": display.entry.entry_id, **extra,
    })
    return await ws.receive_json()


async def test_upload_service(hass, display, hass_read_only_user):
    with pytest.raises(Unauthorized):
        await _call(hass, display, str(display.file), hass_read_only_user)
    assert not display.commands
    await _call(hass, display, "media-source://media_source/local/test%20image.png")
    assert display.commands[-2:] == ["HW", "HR"]
    display.readback = 0
    with pytest.raises(HomeAssistantError, match="activation"):
        await _call(hass, display, str(display.file))


async def test_reject_unsafe_paths(hass, display, tmp_path):
    outside = tmp_path / "other.png"
    outside.write_bytes(display.file.read_bytes())
    link = display.file.with_name("link.png")
    link.symlink_to(outside)
    for name in (str(outside), str(link), "https://example.org/a.png", str(link.parent),
                 "media-source://media_source/local/../other.png", "media-source://media_source/absent/x.png"):
        with pytest.raises(HomeAssistantError):
            await _call(hass, display, name)
    assert not display.commands


async def test_ws_admin(hass, display, hass_ws_client, hass_read_only_access_token):
    ws = await hass_ws_client(hass, hass_read_only_access_token)
    assert not (await _ws(ws, display, "status"))["success"]
    assert not display.commands


async def test_ws_picture(hass, display, hass_ws_client):
    ws = await hass_ws_client(hass)
    info = (await _ws(ws, display, "status"))["result"]
    assert info["state"] == "idle"
    invalid = await _ws(ws, display, "start", info, image="xyz")
    assert not invalid["success"] and not display.commands
    sent = await _ws(ws, display, "start", info, image=display.data)
    assert sent["success"] and sent["result"]["revision"] > info["revision"]
    while display.client.pictures.active:
        await asyncio.sleep(0)
    assert display.client.pictures.status()["state"] == "complete"
    assert not (await _ws(ws, display, "clear", info))["success"]
    last = (await _ws(ws, display, "status"))["result"]
    display.client.pictures.new_session()
    assert not (await _ws(ws, display, "clear", last))["success"]
    display.commands.clear()
    fresh = (await _ws(ws, display, "status"))["result"]
    display.readback = 0
    assert (await _ws(ws, display, "toggle", fresh, enabled=False))["success"]
    assert "HN" not in display.commands
    assert display.commands[-2:] == ["HW", "HR"]


async def test_entry_changes_while_encoding(hass, display):
    def replace(*_):
        display.entry.runtime_data = Display().client
        return bytes(3000)

    with patch.object(picture_api, "encode_picture", replace), pytest.raises(HomeAssistantError):
        await _call(hass, display, str(display.file))
    assert not display.commands and not display.entry.runtime_data.pictures.active

async def test_media_browser_selection(hass, display):
    await _call(hass, display, {
        "media_content_type": "image/png", "metadata": {"title": "test"},
        "media_content_id": "media-source://media_source/local/test%20image.png",
    })
    assert display.commands[-2:] == ["HW", "HR"]


async def test_ws_clear_and_toggle_readback(hass, display, hass_ws_client):
    ws = await hass_ws_client(hass)
    info = (await _ws(ws, display, "status", inspect=True))["result"]
    assert info["enabled"] is True
    assert display.commands == ["HR"]
    display.readback = 0
    assert (await _ws(ws, display, "clear", info))["success"]
    while display.client.pictures.active:
        await asyncio.sleep(0)
    done = (await _ws(ws, display, "status"))["result"]
    assert done["enabled"] is False
    assert done["state"] == "complete"
    assert 0 < done["blocks"] == done["confirmed"]
    assert done["size"] >= 2533
    assert display.data not in repr(done)


async def test_unsupported_machine_and_unloaded_entry(hass, display):
    display.entry.runtime_data = None
    with pytest.raises(HomeAssistantError, match="offline"):
        await _call(hass, display, str(display.file))
    display.entry.runtime_data = Display("795").client
    with pytest.raises(HomeAssistantError, match="unsupported"):
        await _call(hass, display, str(display.file))
