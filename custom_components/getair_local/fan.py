"""Fan platform: one fan per ventilation zone, with the app's modes as presets."""
from __future__ import annotations

import time
from typing import Any

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import GetAirConfigEntry
from .entity import GetAirEntity
from .flake import (
    DEFAULT_TIMED_MINUTES,
    MODE_OPTIONS,
    P_DEADLINE_ID,
    P_MODE,
    P_SPEED,
    TIMED_MODES,
    FlakeError,
    manual_mode,
    mode_to_option,
    option_to_mode,
)

MAX_SPEED = 4.0  # app range 0..4


async def async_setup_entry(hass: HomeAssistant, entry: GetAirConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_entities(GetAirFan(coordinator, "ventilation", addr) for addr in coordinator.client.zone_addrs)


class GetAirFan(GetAirEntity, FanEntity):
    _attr_supported_features = (
        FanEntityFeature.SET_SPEED
        | FanEntityFeature.PRESET_MODE
        | FanEntityFeature.TURN_ON
        | FanEntityFeature.TURN_OFF
    )
    _attr_speed_count = 4
    _attr_preset_modes = MODE_OPTIONS
    _attr_name = None

    @property
    def percentage(self) -> int | None:
        speed = self._zone(P_SPEED)
        return None if speed is None else round(max(0.0, min(speed, MAX_SPEED)) / MAX_SPEED * 100)

    @property
    def preset_mode(self) -> str | None:
        mode = self._zone(P_MODE)
        return None if mode is None else mode_to_option(mode)

    @property
    def is_on(self) -> bool | None:
        speed, mode = self._zone(P_SPEED), self._zone(P_MODE)
        if speed is None or mode is None:
            return None
        # manual mode with speed 0 is "off" in the official app; every other mode is running
        return speed > 0 if (mode & 0xF0) == 0 else True

    async def _write(self, values: dict[int, Any]) -> None:
        try:
            await self.coordinator.client.async_set(self._zone_addr, values)
        except FlakeError as err:
            raise HomeAssistantError(str(err)) from err

    async def async_set_percentage(self, percentage: int) -> None:
        mode = self._zone(P_MODE, 0)
        values: dict[int, Any] = {P_SPEED: float(percentage / 100 * MAX_SPEED)}
        if (mode & 0xF0) != 0:  # like the app's slider: leave auto/timed modes, go manual
            values[P_MODE] = manual_mode(mode)
        await self._write(values)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        values: dict[int, Any] = {P_MODE: option_to_mode(preset_mode, self._zone(P_MODE, 0))}
        if preset_mode in TIMED_MODES:
            # timed modes run until a deadline (unix time); EXPERIMENTAL
            values[P_DEADLINE_ID] = int(time.time()) + DEFAULT_TIMED_MINUTES[preset_mode] * 60
        await self._write(values)

    async def async_turn_on(self, percentage: int | None = None, preset_mode: str | None = None, **kwargs: Any) -> None:
        if preset_mode is not None:
            await self.async_set_preset_mode(preset_mode)
        else:
            await self.async_set_percentage(percentage if percentage is not None else 50)

    async def async_turn_off(self, **kwargs: Any) -> None:
        # "off" = manual mode with speed 0 (as in the official app)
        await self._write({P_MODE: manual_mode(self._zone(P_MODE, 0)), P_SPEED: 0.0})
