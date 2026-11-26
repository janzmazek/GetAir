"""Select platform: pick which saved weekly schedule governs a zone (or turn it off).

Schedules themselves are created/edited in the official app, which already has a proper
weekly editor for them; this only lets you switch between the ones you've already built there.
"""
from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import GetAirConfigEntry
from .entity import GetAirEntity
from .flake import NUM_SCHEDULE_SLOTS, P_SCHEDULE_NAME_BASE, P_TIME_PROFILE, FlakeError

OFF_OPTION = "off"


async def async_setup_entry(hass: HomeAssistant, entry: GetAirConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_entities(GetAirScheduleSelect(coordinator, addr) for addr in coordinator.client.zone_addrs)


class GetAirScheduleSelect(GetAirEntity, SelectEntity):
    _attr_name = None
    _attr_translation_key = "schedule"

    def __init__(self, coordinator, zone_addr: int) -> None:
        super().__init__(coordinator, "schedule", zone_addr)

    def _slot_names(self) -> dict[int, str]:
        names = {}
        for i in range(NUM_SCHEDULE_SLOTS):
            name = self._system(P_SCHEDULE_NAME_BASE + i)
            if name:
                names[i + 1] = name
        return names

    @property
    def options(self) -> list[str]:
        return [OFF_OPTION, *self._slot_names().values()]

    @property
    def current_option(self) -> str | None:
        active = self._zone(P_TIME_PROFILE)
        if active is None:
            return None
        if active == 0:
            return OFF_OPTION
        return self._slot_names().get(active)

    async def async_select_option(self, option: str) -> None:
        if option == OFF_OPTION:
            slot = 0
        else:
            matches = [i for i, name in self._slot_names().items() if name == option]
            if not matches:
                raise HomeAssistantError(f"Unknown schedule '{option}'")
            slot = matches[0]
        try:
            await self.coordinator.client.async_set(self._zone_addr, {P_TIME_PROFILE: slot})
        except FlakeError as err:
            raise HomeAssistantError(str(err)) from err
