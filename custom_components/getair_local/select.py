"""Select platform: pick which saved weekly schedule governs a zone, and define them."""
from __future__ import annotations

import voluptuous as vol
from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import GetAirConfigEntry
from .const import ATTR_ENTRIES, ATTR_NAME, ATTR_SLOT, SERVICE_SET_SCHEDULE
from .entity import GetAirEntity
from .flake import (
    NUM_SCHEDULE_SLOTS,
    P_SCHEDULE_DATA_BASE,
    P_SCHEDULE_NAME_BASE,
    P_TIME_PROFILE,
    SCHEDULE_ACTION_AUTOMATIC,
    SCHEDULE_ACTION_VENTILATE,
    SCHEDULE_DAYS,
    SCHEDULE_DIRECTIONS,
    FlakeError,
    ScheduleEntry,
    encode_schedule,
)

OFF_OPTION = "off"

SCHEDULE_ENTRY_SCHEMA = vol.Schema(
    {
        vol.Required("day"): vol.In(SCHEDULE_DAYS),
        vol.Required("time"): cv.time,
        vol.Required("action"): vol.In([SCHEDULE_ACTION_VENTILATE, SCHEDULE_ACTION_AUTOMATIC]),
        vol.Required("speed"): vol.All(vol.Coerce(float), vol.Range(min=0, max=4)),
        vol.Optional("direction", default="normal"): vol.In(list(SCHEDULE_DIRECTIONS)),
    }
)


async def async_setup_entry(hass: HomeAssistant, entry: GetAirConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    async_add_entities(GetAirScheduleSelect(coordinator, addr) for addr in coordinator.client.zone_addrs)

    platform = entity_platform.async_get_current_platform()
    platform.async_register_entity_service(
        SERVICE_SET_SCHEDULE,
        {
            vol.Required(ATTR_SLOT): vol.All(vol.Coerce(int), vol.Range(min=1, max=NUM_SCHEDULE_SLOTS)),
            vol.Required(ATTR_NAME): cv.string,
            vol.Required(ATTR_ENTRIES): [SCHEDULE_ENTRY_SCHEMA],
        },
        "async_set_schedule",
    )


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

    async def async_set_schedule(self, slot: int, name: str, entries: list[dict]) -> None:
        """Define (or replace) one of the saved weekly schedules."""
        schedule_entries = [
            ScheduleEntry(
                day=SCHEDULE_DAYS.index(e["day"]),
                hour=e["time"].hour,
                minute=e["time"].minute,
                action=e["action"],
                direction=e["direction"],
                level=e["speed"],
            )
            for e in entries
        ]
        raw = encode_schedule(schedule_entries)
        try:
            await self.coordinator.client.async_set(
                self.coordinator.client.system_addr,
                {P_SCHEDULE_NAME_BASE + slot - 1: name, P_SCHEDULE_DATA_BASE + slot - 1: raw},
            )
        except FlakeError as err:
            raise HomeAssistantError(str(err)) from err
