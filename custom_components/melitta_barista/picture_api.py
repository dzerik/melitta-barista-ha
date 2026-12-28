"""Home Assistant entry points for lock-screen pictures."""
from __future__ import annotations

from base64 import b64decode
from pathlib import Path
from urllib.parse import unquote

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.selector import MediaSelector
from homeassistant.helpers.service import async_register_admin_service

from .const import DOMAIN
from .picture_image import MAX_SOURCE, PictureError, encode_picture, picture_spec

UPLOAD = "upload_flying_picture"
_PREFIX = f"{DOMAIN}/flying_picture/"
_MEDIA = "media-source://media_source/"
_ENTRY = vol.All(str, vol.Length(min=1, max=128))
_LOCATION = vol.All(str, vol.Length(min=1, max=4096))
_MEDIA_PICKER = MediaSelector({"accept": ["image/jpeg", "image/png", "image/webp"]})
_GUARD = {
    vol.Required("session"): vol.All(str, vol.Length(min=32, max=32)),
    vol.Required("revision"): vol.All(int, vol.Range(min=0)),
}
_COMMANDS = {
    "status": {vol.Optional("inspect", default=False): bool},
    "start": {**_GUARD, vol.Required("image"): vol.All(str, vol.Length(min=1, max=2_500_000))},
    "clear": _GUARD,
    "toggle": {**_GUARD, vol.Required("enabled"): bool},
    "cancel": _GUARD,
}


def _local_image(media_dirs: dict[str, str], location: str) -> bytes:
    """Read one bounded, regular image from a configured HA media directory."""
    try:
        if location.startswith(_MEDIA):
            source, _, name = location[len(_MEDIA):].partition("/")
            roots = [Path(media_dirs[source]).resolve(strict=True)]
            path = roots[0] / unquote(name)
        else:
            path = Path(location)
            if not path.is_absolute():
                raise PictureError("invalid_image")
            roots = [Path(root).resolve() for root in media_dirs.values()]
        path = path.resolve(strict=True)
        if not any(path.is_relative_to(root) for root in roots) or not path.is_file():
            raise PictureError("invalid_image")
        with path.open("rb") as stream:
            return stream.read(MAX_SOURCE + 1)
    except (OSError, KeyError, ValueError, RuntimeError) as err:
        raise PictureError("invalid_image") from err


def _client(hass, entry_id):
    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise PictureError("unsupported")
    client = getattr(entry, "runtime_data", None)
    if client is None or not client.connected:
        raise PictureError("offline")
    if picture_spec(client) is None:
        raise PictureError("unsupported")
    return client


async def _start(hass, entry_id, client, source, *, local=False, clear=False):
    controller = client.pictures
    if controller.active:
        raise PictureError("busy")
    session, revision = controller.session, controller.status()["revision"]
    spec = picture_spec(client)
    media_dirs = dict(hass.config.media_dirs)

    def prepare():
        if clear:
            return encode_picture(None, spec)
        try:
            raw = _local_image(media_dirs, source) if local else b64decode(source, validate=True)
        except ValueError as err:
            raise PictureError("invalid_image") from err
        return encode_picture(raw, spec)

    jpeg = await hass.async_add_executor_job(prepare)
    if (_client(hass, entry_id) is not client or controller.session != session
            or controller.status()["revision"] != revision or picture_spec(client) != spec):
        raise PictureError("stale")
    return controller.start(jpeg, clear=clear)


async def _upload(call: ServiceCall) -> None:
    try:
        entry_id = call.data["entry_id"]
        client = _client(call.hass, entry_id)
        image = call.data["image"]
        location = image if isinstance(image, str) else image["media_content_id"]
        task = await _start(call.hass, entry_id, client, location, local=True)
        result = await task
        if result["state"] != "complete":
            raise PictureError(result["error"] or result["state"])
    except PictureError as err:
        raise HomeAssistantError(f"Flying Picture ({err})") from err


async def _dispatch(hass, msg):
    action = msg["type"][len(_PREFIX):]
    entry_id = msg["entry_id"]
    client = _client(hass, entry_id)
    controller = client.pictures
    status = controller.status()
    if action == "status":
        toggle = picture_spec(client).toggle
        if msg["inspect"] and toggle is not None and not controller.active:
            def current() -> bool:
                return (client.connected and controller.session == status["session"]
                        and controller.status()["revision"] == status["revision"])

            value = await client.read_setting(toggle, send_guard=current)
            if current():
                controller.enabled = bool(value) if value in (0, 1) else None
        return controller.status()
    if any(status[key] != msg[key] for key in ("session", "revision")):
        raise PictureError("stale")
    if action == "cancel":
        controller.cancel()
    elif action == "toggle":
        return await controller.set_enabled(msg["enabled"])
    else:
        await _start(hass, entry_id, client, msg.get("image"), clear=action == "clear")
    return controller.status()


@websocket_api.require_admin
@websocket_api.async_response
async def _handle(hass, connection, msg):
    try:
        result = await _dispatch(hass, msg)
    except PictureError as err:
        connection.send_error(msg["id"], str(err), "Flying Picture")
    else:
        connection.send_result(msg["id"], result)


@callback
def register(hass: HomeAssistant) -> None:
    """Register admin-only operations and retain WS handlers across reloads."""
    if not hass.services.has_service(DOMAIN, UPLOAD):
        async_register_admin_service(hass, DOMAIN, UPLOAD, _upload, vol.Schema({
            vol.Required("entry_id"): _ENTRY,
            vol.Required("image"): vol.Any(_LOCATION, _MEDIA_PICKER),
        }))
    if hass.data.get(_PREFIX):
        return
    for action, fields in _COMMANDS.items():
        name = f"{_PREFIX}{action}"
        schema = {vol.Required("type"): name, vol.Required("entry_id"): _ENTRY, **fields}
        websocket_api.async_register_command(
            hass, name, _handle, websocket_api.BASE_COMMAND_MESSAGE_SCHEMA.extend(schema),
        )
    hass.data[_PREFIX] = True
