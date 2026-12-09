"""Nearest room and rough distance for devices that use Bluetooth."""
from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfLength
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_TRACKED, DOMAIN
from .coordinator import WifiScanCoordinator
from .entity import tracked_device_info
from .helpers import uses_bluetooth


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: WifiScanCoordinator = entry.runtime_data
    sensors = [
        cls(coordinator, key)
        for key in entry.options.get(CONF_TRACKED, [])
        if uses_bluetooth(entry, key)
        for cls in (NearestRoomSensor, DistanceSensor)
    ]
    # Remove sensors of devices that no longer use Bluetooth.
    wanted = {sensor.unique_id for sensor in sensors}
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if item.domain == "sensor" and item.unique_id not in wanted:
            registry.async_remove(item.entity_id)
    async_add_entities(sensors)


class _LocationSensor(CoordinatorEntity[WifiScanCoordinator], SensorEntity):
    _attr_has_entity_name = True
    suffix: str

    def __init__(self, coordinator: WifiScanCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f"{DOMAIN}_{key}_{self.suffix}"
        self._attr_device_info = tracked_device_info(coordinator, key)

    @property
    def available(self) -> bool:
        return True


class NearestRoomSensor(_LocationSensor):
    """Area of the Bluetooth adapter or proxy hearing the device best."""

    suffix = "room"
    _attr_translation_key = "nearest_room"
    _attr_icon = "mdi:map-marker-radius"

    @property
    def native_value(self) -> str | None:
        location = self.coordinator.location(self._key)
        return (location["area"] or location["scanner"]) if location else None

    @property
    def extra_state_attributes(self) -> dict:
        location = self.coordinator.location(self._key)
        if not location:
            return {}
        return {"scanner": location["scanner"], "rssi": location["rssi"]}


class DistanceSensor(_LocationSensor):
    """Rough distance from that scanner, worked out from signal strength."""

    suffix = "distance"
    _attr_translation_key = "distance"
    _attr_device_class = SensorDeviceClass.DISTANCE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfLength.FEET
    _attr_suggested_unit_of_measurement = UnitOfLength.FEET
    _attr_suggested_display_precision = 0

    @property
    def native_value(self) -> float | None:
        location = self.coordinator.location(self._key)
        return location["distance_ft"] if location else None
