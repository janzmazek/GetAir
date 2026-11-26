"""Fan platform: one fan per ventilation zone, with the app's modes as presets."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

import voluptuous as vol
from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import GetAirConfigEntry
from .const import ATTR_DURATION, ATTR_MODE, SERVICE_SET_TIMED_MODE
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

MAX_SPEED = 4.0  # app range 0..4, in steps of 0.1 (wire value is round(speed * 10))
SPEED_COUNT = 40  # 4.0 / 0.1


async def async_setup_entry(hass: HomeAssistant, entry: GetAirConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_entities(GetAirFan(coordinator, "ventilation", addr) for addr in coordinator.client.zone_addrs)

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_SET_TIMED_MODE,
        {
            vol.Required(ATTR_MODE): vol.In(TIMED_MODES),
            vol.Optional(ATTR_DURATION): vol.All(vol.Coerce(int), vol.Range(min=1, max=1440)),
        },
        "async_set_timed_mode",
    )


class GetAirFan(GetAirEntity, FanEntity):
    _attr_supported_features = (
        FanEntityFeature.SET_SPEED
        | FanEntityFeature.PRESET_MODE
        | FanEntityFeature.TURN_ON
        | FanEntityFeature.TURN_OFF
    )
    _attr_speed_count = SPEED_COUNT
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

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        mode = self._zone(P_MODE)
        if mode is None or (mode & 0xF0) == 0:
            return None
        deadline = self._zone(P_DEADLINE_ID)
        if not deadline:
            return None
        return {"timed_mode_until": datetime.fromtimestamp(deadline, tz=timezone.utc).isoformat()}

    async def _write(self, values: dict[int, Any]) -> None:
        try:
            await self.coordinator.client.async_set(self._zone_addr, values)
        except FlakeError as err:
            raise HomeAssistantError(str(err)) from err

    async def async_set_percentage(self, percentage: int) -> None:
        mode = self._zone(P_MODE, 0)
        if (mode & 0xF0) != 0:  # like the app's slider: leave auto/timed modes, go manual
            # the device rejects (result -11) a single SET_PROPS that changes mode and speed
            # together when coming out of auto/timed mode, so this has to be two writes
            await self._write({P_MODE: manual_mode(mode)})
        await self._write({P_SPEED: round(percentage / 100 * MAX_SPEED, 1)})

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        values: dict[int, Any] = {P_MODE: option_to_mode(preset_mode, self._zone(P_MODE, 0))}
        if preset_mode in TIMED_MODES:
            # timed modes run until a deadline (unix time); EXPERIMENTAL
            values[P_DEADLINE_ID] = int(time.time()) + DEFAULT_TIMED_MINUTES[preset_mode] * 60
        await self._write(values)

    async def async_set_timed_mode(self, mode: str, duration: int | None = None) -> None:
        """Like async_set_preset_mode, but with an explicit duration in minutes."""
        minutes = DEFAULT_TIMED_MINUTES[mode] if duration is None else duration
        await self._write(
            {
                P_MODE: option_to_mode(mode, self._zone(P_MODE, 0)),
                P_DEADLINE_ID: int(time.time()) + minutes * 60,
            }
        )

    async def async_turn_on(self, percentage: int | None = None, preset_mode: str | None = None, **kwargs: Any) -> None:
        if preset_mode is not None:
            await self.async_set_preset_mode(preset_mode)
        else:
            await self.async_set_percentage(percentage if percentage is not None else 50)

    async def async_turn_off(self, **kwargs: Any) -> None:
        # "off" = manual mode with speed 0 (as in the official app)
        await self._write({P_MODE: manual_mode(self._zone(P_MODE, 0)), P_SPEED: 0.0})
