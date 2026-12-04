"""Base entity for iFLO devices."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import IfloCoordinator


class IfloDeviceEntity(CoordinatorEntity[IfloCoordinator]):
    """Base entity representing an iFLO drain-line cleaner unit."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: IfloCoordinator, device_id: str) -> None:
        """Initialize the iFLO device entity."""
        super().__init__(coordinator)
        self._device_id = device_id
        dev = coordinator.data.devices.get(device_id, {})
        location_name = coordinator.data.device_location_names.get(device_id)
        firmware = dev.get("firmwareVersion")

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device_id)},
            manufacturer="iFLO",
            model="iFLO Smart AC Drain Line Cleaner",
            name=str(dev.get("name") or f"iFLO {device_id}"),
            sw_version=str(firmware) if firmware else None,
            suggested_area=location_name,
        )

    @property
    def device(self) -> dict[str, Any]:
        """Return the current raw device payload."""
        return self.coordinator.data.devices.get(self._device_id, {})

    @property
    def available(self) -> bool:
        """Return True when the coordinator has data for this device.

        iFLO units deep-sleep between scheduled wake-ups, so cloud fields like
        isOnline/isRecentlyConnected are intentionally not used for availability.
        """
        return super().available and bool(self.device)
