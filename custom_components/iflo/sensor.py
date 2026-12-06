"""Sensor platform for the iFLO integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import (
    camel_to_snake,
    get_device_issues,
    get_effective_dispenses_left,
    parse_iso_datetime,
)
from .coordinator import IfloConfigEntry, IfloCoordinator
from .entity import IfloDeviceEntity


@dataclass(frozen=True, kw_only=True)
class IfloSensorEntityDescription(SensorEntityDescription):
    """Describe an iFLO sensor entity."""

    value_fn: Callable[[dict[str, Any]], Any]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None


def _get_bottle(dev: dict[str, Any]) -> dict[str, Any]:
    bottle = dev.get("bottle")
    return bottle if isinstance(bottle, dict) else {}


def _bottle_level(dev: dict[str, Any]) -> int | None:
    bottle = _get_bottle(dev)
    left = get_effective_dispenses_left(dev)
    size = bottle.get("size")
    if isinstance(left, (int, float)) and isinstance(size, (int, float)) and size > 0:
        return max(0, min(100, round((left / size) * 100)))
    return None


def _dispense_attrs(dev: dict[str, Any]) -> dict[str, Any] | None:
    bottle = _get_bottle(dev)
    if not bottle:
        return None
    return {
        "bottle_size": bottle.get("size"),
        "dispense_number": bottle.get("dispenseNumber"),
        "projected_dispense_left": bottle.get("projectedDispenseLeft"),
        "fluid_type": bottle.get("fluidType"),
        "dispense_time_sec": bottle.get("dispenseTime"),
        "bottle_installed_at": bottle.get("installedAt"),
    }


def _issues_attrs(dev: dict[str, Any]) -> dict[str, Any]:
    return {
        "issues": get_device_issues(dev),
        "offline_task_issue": dev.get("offlineTaskIssue"),
    }


SENSOR_DESCRIPTIONS: tuple[IfloSensorEntityDescription, ...] = (
    IfloSensorEntityDescription(
        key="battery",
        translation_key="battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda dev: dev.get("batteryLevel"),
    ),
    IfloSensorEntityDescription(
        key="connection_level",
        translation_key="connection_level",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda dev: dev.get("connectionLevel"),
    ),
    IfloSensorEntityDescription(
        key="dispenses_remaining",
        translation_key="dispenses_remaining",
        native_unit_of_measurement="dispenses",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=get_effective_dispenses_left,
        attrs_fn=_dispense_attrs,
    ),
    IfloSensorEntityDescription(
        key="bottle_level",
        translation_key="bottle_level",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=_bottle_level,
    ),
    IfloSensorEntityDescription(
        key="dispense_frequency",
        translation_key="dispense_frequency",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.DAYS,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda dev: _get_bottle(dev).get("frequency"),
    ),
    IfloSensorEntityDescription(
        key="bottle_status",
        translation_key="bottle_status",
        value_fn=lambda dev: camel_to_snake(dev.get("bottleStatus")),
    ),
    IfloSensorEntityDescription(
        key="bottle_sensor_status",
        translation_key="bottle_sensor_status",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda dev: camel_to_snake(dev.get("bottleSensorStatus")),
    ),
    IfloSensorEntityDescription(
        key="issues_count",
        translation_key="issues_count",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda dev: len(get_device_issues(dev)),
        attrs_fn=_issues_attrs,
    ),
    IfloSensorEntityDescription(
        key="last_connection",
        translation_key="last_connection",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda dev: parse_iso_datetime(dev.get("lastConnectionDate")),
    ),
    IfloSensorEntityDescription(
        key="next_connection",
        translation_key="next_connection",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda dev: parse_iso_datetime(dev.get("scheduledConnectionDate")),
    ),
    IfloSensorEntityDescription(
        key="last_dispense",
        translation_key="last_dispense",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda dev: parse_iso_datetime(dev.get("lastDispenseDate")),
    ),
    IfloSensorEntityDescription(
        key="next_dispense",
        translation_key="next_dispense",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda dev: parse_iso_datetime(dev.get("scheduledDispenseDate")),
    ),
    IfloSensorEntityDescription(
        key="protected_until",
        translation_key="protected_until",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda dev: parse_iso_datetime(dev.get("protectedUntil")),
    ),
    IfloSensorEntityDescription(
        key="wifi_ssid",
        translation_key="wifi_ssid",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda dev: dev.get("networkName"),
    ),
    IfloSensorEntityDescription(
        key="local_ip",
        translation_key="local_ip",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda dev: dev.get("localIpAddress"),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IfloConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up iFLO sensor entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        IfloSensorEntity(coordinator, device_id, description)
        for device_id in coordinator.data.devices
        for description in SENSOR_DESCRIPTIONS
    )


class IfloSensorEntity(IfloDeviceEntity, SensorEntity):
    """Representation of an iFLO sensor."""

    entity_description: IfloSensorEntityDescription

    def __init__(
        self,
        coordinator: IfloCoordinator,
        device_id: str,
        description: IfloSensorEntityDescription,
    ) -> None:
        """Initialize an iFLO sensor."""
        super().__init__(coordinator, device_id)
        self.entity_description = description
        self._attr_unique_id = f"{device_id}_{description.key}"

    @property
    def native_value(self) -> Any:
        """Return the sensor value."""
        return self.entity_description.value_fn(self.device)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return optional extra state attributes."""
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.device)
