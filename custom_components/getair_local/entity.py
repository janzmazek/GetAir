"""Base entity."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import GetAirCoordinator
from .const import DOMAIN
from .flake import P_NAME, P_ZONE_NUMBER


class GetAirEntity(CoordinatorEntity[GetAirCoordinator]):
    """Entity bound to the system (addr None) or one zone object."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: GetAirCoordinator, key: str, zone_addr: int | None = None) -> None:
        super().__init__(coordinator)
        client = coordinator.client
        self._zone_addr = zone_addr
        sid = client.system_id
        scope = "system" if zone_addr is None else f"zone{client.zone(zone_addr, P_ZONE_NUMBER, 1)}"
        self._attr_unique_id = f"{sid}_{scope}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, sid)},
            name="getAir ventilation",
            manufacturer="getAir",
            model=client.model,
            sw_version=client.firmware,
        )
        if zone_addr is not None and len(client.zone_addrs) > 1:
            self._attr_translation_placeholders = {"zone": str(client.zone(zone_addr, P_NAME, scope))}

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.client.connected

    def _zone(self, pid: int, default=None):
        return self.coordinator.client.zone(self._zone_addr, pid, default)

    def _system(self, pid: int, default=None):
        return self.coordinator.client.system(pid, default)
