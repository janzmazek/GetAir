"""Sensors."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfPressure, UnitOfTemperature, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import GetAirConfigEntry
from .entity import GetAirEntity
from .flake import (
    P_AQI,
    P_AQI_ACCURACY,
    P_DEADLINE_ID,
    P_FILTER_HOURS,
    P_HUMIDITY,
    P_MODE,
    P_PRESSURE,
    P_RUN_HOURS,
    P_TEMPERATURE,
    FlakeClient,
)


@dataclass(frozen=True, kw_only=True)
class GetAirSensorDescription(SensorEntityDescription):
    value_fn: Callable[[FlakeClient, int | None], float | None]


def _zone_filter_hours(client: FlakeClient, addr: int | None) -> int | None:
    run, at_change = client.zone(addr, P_RUN_HOURS), client.zone(addr, P_FILTER_HOURS)
    return None if run is None or at_change is None else max(0, run - at_change)


def _zone_timed_mode_until(client: FlakeClient, addr: int | None) -> datetime | None:
    mode, deadline = client.zone(addr, P_MODE), client.zone(addr, P_DEADLINE_ID)
    if mode is None or (mode & 0xF0) == 0 or not deadline:
        return None
    return datetime.fromtimestamp(deadline, tz=timezone.utc)


SYSTEM_SENSORS = (
    GetAirSensorDescription(
        key="temperature", device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS, state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1, value_fn=lambda c, a: c.system(P_TEMPERATURE),
    ),
    GetAirSensorDescription(
        key="humidity", device_class=SensorDeviceClass.HUMIDITY,
        native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0, value_fn=lambda c, a: c.system(P_HUMIDITY),
    ),
    GetAirSensorDescription(
        key="pressure", device_class=SensorDeviceClass.ATMOSPHERIC_PRESSURE,
        native_unit_of_measurement=UnitOfPressure.HPA, state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0, value_fn=lambda c, a: c.system(P_PRESSURE),
    ),
    GetAirSensorDescription(
        key="air_quality_index", device_class=SensorDeviceClass.AQI,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0, value_fn=lambda c, a: c.system(P_AQI),
    ),
    GetAirSensorDescription(
        key="air_quality_accuracy", entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False, value_fn=lambda c, a: c.system(P_AQI_ACCURACY),
    ),
)
ZONE_SENSORS = (
    GetAirSensorDescription(
        key="run_hours", device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS, state_class=SensorStateClass.TOTAL_INCREASING,
        entity_registry_enabled_default=False, value_fn=lambda c, a: c.zone(a, P_RUN_HOURS),
    ),
    GetAirSensorDescription(
        key="filter_hours", device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS, state_class=SensorStateClass.MEASUREMENT,
        value_fn=_zone_filter_hours,
    ),
    GetAirSensorDescription(
        key="timed_mode_until", device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_zone_timed_mode_until,
    ),
)


async def async_setup_entry(hass: HomeAssistant, entry: GetAirConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    coordinator = entry.runtime_data
    entities = [GetAirSensor(coordinator, d) for d in SYSTEM_SENSORS]
    for addr in coordinator.client.zone_addrs:
        entities += [GetAirSensor(coordinator, d, addr) for d in ZONE_SENSORS]
    async_add_entities(entities)


class GetAirSensor(GetAirEntity, SensorEntity):
    entity_description: GetAirSensorDescription

    def __init__(self, coordinator, description: GetAirSensorDescription, zone_addr: int | None = None) -> None:
        super().__init__(coordinator, description.key, zone_addr)
        self.entity_description = description

    @property
    def native_value(self):
        value = self.entity_description.value_fn(self.coordinator.client, self._zone_addr)
        return None if value is None else round(value, 2) if isinstance(value, float) else value
