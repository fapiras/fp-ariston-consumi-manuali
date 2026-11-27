"""A settings outage must not discard a fresh state or mask a state outage."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from homeassistant.helpers.update_coordinator import UpdateFailed
from custom_components.fp_ariston_consumi.coordinator import DeviceDataUpdateCoordinator
from custom_components.fp_ariston_consumi.const import COORDINATOR
from custom_components.fp_ariston_consumi.vendor.ariston_net_api import ConnectionException
from .test_setup import fake_device


async def test_settings_500_does_not_discard_state_and_next_poll_recovers(hass):
    device = SimpleNamespace(name='Boiler', async_update_settings=AsyncMock(side_effect=ConnectionException(500)))
    state = AsyncMock(return_value={'temperature':47})
    c = DeviceDataUpdateCoordinator(hass, device,600,COORDINATOR,state)
    assert await c._async_update_device_state() == {'temperature':47}
    assert c.settings_update_success is False
    assert c.settings_error == 'HTTP 500'
    state.assert_awaited_once()
    device.async_update_settings.assert_awaited_once()
    device.async_update_settings.side_effect = None
    await c._async_update_device_state()
    assert c.settings_update_success is True
    assert c.settings_error is None


async def test_state_500_remains_an_error_and_does_not_request_settings(hass):
    device = SimpleNamespace(name='Boiler',async_update_settings=AsyncMock())
    c = DeviceDataUpdateCoordinator(hass,device,600,COORDINATOR,AsyncMock(side_effect=ConnectionException(500)))
    with pytest.raises(UpdateFailed,match='500'):
        await c._async_update_device_state()
    device.async_update_settings.assert_not_awaited()


async def test_optional_coordinators_do_not_refresh_core_settings(hass):
    device = SimpleNamespace(name='Boiler',async_update_settings=AsyncMock())
    c = DeviceDataUpdateCoordinator(hass,device,600,'bus_errors_coordinator',AsyncMock(return_value=[]))
    assert await c._async_update_device_state() == []
    device.async_update_settings.assert_not_awaited()


async def test_lydos_recovers_from_an_isolated_500_in_the_same_poll(hass, monkeypatch):
    monkeypatch.setattr(
        "custom_components.fp_ariston_consumi.coordinator.STATE_RETRY_DELAY_SECONDS", 0
    )
    device = fake_device()
    state = device.api.async_get_velis_plant_data
    coordinator = DeviceDataUpdateCoordinator(
        hass, device, 600, COORDINATOR, device.async_update_state
    )
    availability = []
    remove_listener = coordinator.async_add_listener(
        lambda: availability.append(coordinator.last_update_success)
    )
    try:
        await coordinator.async_refresh()
        state.reset_mock()
        device.api.async_get_velis_plant_settings.reset_mock()
        state.side_effect = [ConnectionException(500), {"temp": 49.0}]

        await coordinator._async_refresh(scheduled=True)

        assert availability == [True, True]
        assert device.data["temp"] == 49.0
        assert state.await_count == 2
        device.api.async_get_velis_plant_settings.assert_awaited_once()
        device.api._async_get.assert_not_awaited()
    finally:
        remove_listener()


async def test_lydos_persistent_500_returns_to_one_read_per_poll(hass, monkeypatch, caplog):
    monkeypatch.setattr(
        "custom_components.fp_ariston_consumi.coordinator.STATE_RETRY_DELAY_SECONDS", 0
    )
    device = fake_device()
    state = device.api.async_get_velis_plant_data
    coordinator = DeviceDataUpdateCoordinator(
        hass, device, 600, COORDINATOR, device.async_update_state
    )
    await coordinator.async_refresh()
    state.reset_mock()
    device.api.async_get_velis_plant_settings.reset_mock()
    state.side_effect = ConnectionException(500)

    await coordinator._async_refresh(scheduled=True)
    assert coordinator.last_update_success is False
    assert "Lydos state retry also failed" in caplog.text
    assert state.await_count == 2

    await coordinator._async_refresh(scheduled=True)
    assert coordinator.last_update_success is False
    assert state.await_count == 3
    device.api.async_get_velis_plant_settings.assert_not_awaited()

    state.side_effect = None
    await coordinator._async_refresh(scheduled=True)
    assert coordinator.last_update_success is True
    assert state.await_count == 4
