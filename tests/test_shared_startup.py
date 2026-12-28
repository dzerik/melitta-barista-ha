"""Two config entries starting at once must share their HA resources."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.melitta_barista import (
    _async_register_panel,
    _async_unregister_panel,
    sommelier_api,
)


async def _yield_once(*args):
    await asyncio.sleep(0)


async def test_two_entries_register_one_panel_and_one_static_route():
    hass = MagicMock(data={})
    static = hass.http.async_register_static_paths = AsyncMock(side_effect=_yield_once)
    with (
        patch("homeassistant.loader.async_get_integration", return_value=SimpleNamespace(manifest={})),
        patch("custom_components.melitta_barista.async_register_built_in_panel") as register,
        patch("custom_components.melitta_barista.async_remove_panel"),
    ):
        await asyncio.gather(_async_register_panel(hass), _async_register_panel(hass))
        register.assert_called_once()
        static.assert_awaited_once()
        _async_unregister_panel(hass)
        await _async_register_panel(hass)
        assert register.call_count == 2
        static.assert_awaited_once()


async def test_panel_can_retry_after_registration_failure():
    hass = MagicMock(data={})
    static = hass.http.async_register_static_paths = AsyncMock()
    with (
        patch("homeassistant.loader.async_get_integration", return_value=SimpleNamespace(manifest={})),
        patch("custom_components.melitta_barista.async_register_built_in_panel",
              side_effect=[ValueError("test failure"), None]) as register,
    ):
        with pytest.raises(ValueError, match="test failure"):
            await _async_register_panel(hass)
        await _async_register_panel(hass)
        assert register.call_count == 2
        static.assert_awaited_once()


async def test_two_entries_open_one_sommelier_connection():
    hass = MagicMock(data={})
    with patch("custom_components.melitta_barista.sommelier_db.SommelierDB") as factory:
        factory.return_value.async_setup = AsyncMock(side_effect=_yield_once)
        a, b = await asyncio.gather(sommelier_api._async_get_db(hass), sommelier_api._async_get_db(hass))
        factory.assert_called_once()
        factory.return_value.async_setup.assert_awaited_once()
        assert a is b
