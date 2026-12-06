"""Binary sensor platform for the iFLO integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import get_device_issues, get_effective_dispenses_left
from .coordinator import IfloConfigEntry, IfloCoordinator
from .entity import IfloDeviceEntity


@dataclass(frozen=True, kw_only=True)
class IfloBinarySensorEntityDescription(BinarySensorEntityDescription):
    """Describe an iFLO binary sensor entity."""

    is_on_fn: Callable[[dict[str, Any]], bool | None]
    attrs_fn: Callable[[dict[str, Any]], dict[str, Any] | None] | None = None


def _is_bottle_inserted(dev: dict[str, Any]) -> bool | None:
    status = dev.get("bottleSensorStatus")
    if status is None:
        return None
    return status != "notInserted"


def _problem_is_on(dev: dict[str, Any]) -> bool:
    return bool(
        get_device_issues(dev)
        or dev.get("hasConnectionIssue")
        or dev.get("offlineTaskIssue")
    )


def _problem_attrs(dev: dict[str, Any]) -> dict[str, Any]:
    issues = get_device_issues(dev)
    return {
        "issues": issues,
        "issues_count": len(issues),
    }


def _is_running_low(dev: dict[str, Any]) -> bool | None:
    issues = set(get_device_issues(dev))
    if issues & {"BOTTLE_LAST_DISPENSE", "OFFLINE_BOTTLE_LAST_DISPENSE"}:
        return True
    left = get_effective_dispenses_left(dev)
    if isinstance(left, (int, float)) and not isinstance(left, bool):
        return left <= 1
    return None


BINARY_SENSOR_DESCRIPTIONS: tuple[IfloBinarySensorEntityDescription, ...] = (
    IfloBinarySensorEntityDescription(
        key="problem",
        translation_key="problem",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=_problem_is_on,
        attrs_fn=_problem_attrs,
    ),
    IfloBinarySensorEntityDescription(
        key="connection_issue",
        translation_key="connection_issue",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda dev: bool(dev.get("hasConnectionIssue")),
    ),
    IfloBinarySensorEntityDescription(
        key="bottle_inserted",
        translation_key="bottle_inserted",
        is_on_fn=_is_bottle_inserted,
    ),
    IfloBinarySensorEntityDescription(
        key="running_low",
        translation_key="running_low",
        is_on_fn=_is_running_low,
    ),
    IfloBinarySensorEntityDescription(
        key="external_power",
        translation_key="external_power",
        device_class=BinarySensorDeviceClass.PLUG,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda dev: bool(dev.get("extPowerState")),
    ),
    IfloBinarySensorEntityDescription(
        key="boost_mode",
        translation_key="boost_mode",
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda dev: bool(dev.get("isBoostMode")),
    ),
    IfloBinarySensorEntityDescription(
        key="schedule_synced",
        translation_key="schedule_synced",
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        is_on_fn=lambda dev: bool(dev.get("isScheduleSynced")),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: IfloConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up iFLO binary sensor entities."""
    coordinator = entry.runtime_data
    async_add_entities(
        IfloBinarySensorEntity(coordinator, device_id, description)
        for device_id in coordinator.data.devices
        for description in BINARY_SENSOR_DESCRIPTIONS
    )


class IfloBinarySensorEntity(IfloDeviceEntity, BinarySensorEntity):
    """Representation of an iFLO binary sensor."""

    entity_description: IfloBinarySensorEntityDescription

    def __init__(
        self,
        coordinator: IfloCoordinator,
        device_id: str,
        description: IfloBinarySensorEntityDescription,
    ) -> None:
        """Initialize an iFLO binary sensor."""
        super().__init__(coordinator, device_id)
        self.entity_description = description
        self._attr_unique_id = f"{device_id}_{description.key}"

    @property
    def is_on(self) -> bool | None:
        """Return the binary sensor state."""
        return self.entity_description.is_on_fn(self.device)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return optional extra state attributes."""
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.device)
