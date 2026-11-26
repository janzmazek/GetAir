"""getAir Local: local control of getAir SmartControl ventilation units."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .const import DOMAIN
from .flake import DEFAULT_PORT, FlakeClient, FlakeError

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.FAN, Platform.SENSOR, Platform.SELECT]

type GetAirConfigEntry = ConfigEntry["GetAirCoordinator"]


class GetAirCoordinator(DataUpdateCoordinator[bool]):
    """Push-based coordinator; the periodic refresh only re-establishes the connection."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: FlakeClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=60),
        )
        self.client = client
        client.add_listener(self._handle_push)
        client.add_disconnect_listener(self._handle_disconnect)

    @callback
    def _handle_push(self) -> None:
        self.async_set_updated_data(True)

    @callback
    def _handle_disconnect(self) -> None:
        self.hass.async_create_task(self.async_request_refresh())

    async def _async_update_data(self) -> bool:
        if not self.client.connected:
            try:
                await self.client.async_connect()
            except (FlakeError, OSError, asyncio.TimeoutError) as err:
                raise UpdateFailed(f"Cannot reach getAir unit: {err}") from err
        return True


async def async_setup_entry(hass: HomeAssistant, entry: GetAirConfigEntry) -> bool:
    client = FlakeClient(entry.data[CONF_HOST], entry.data.get(CONF_PORT, DEFAULT_PORT))
    try:
        await client.async_connect()
    except (FlakeError, OSError, asyncio.TimeoutError) as err:
        raise ConfigEntryNotReady(f"Cannot connect to {entry.data[CONF_HOST]}: {err}") from err

    coordinator = GetAirCoordinator(hass, entry, client)
    coordinator.async_set_updated_data(True)
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: GetAirConfigEntry) -> bool:
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.client.async_close()
    return unloaded
