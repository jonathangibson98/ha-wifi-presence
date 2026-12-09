"""Device tracker entities for WiFi Presence."""
from __future__ import annotations

from homeassistant.components.device_tracker import SourceType
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_TRACKED, DOMAIN, SOURCE_BLUETOOTH, SOURCE_WIFI
from .coordinator import WifiScanCoordinator
from .entity import tracked_device_info
from .helpers import ble_address, is_ble_key, is_ibeacon_key, is_radio_key, release_device

# Newer Home Assistant has a tracker base class that does NOT glue the tracker onto
# another integration's device with the same MAC address. That gluing is what made
# trackers disappear: when the other integration removed or rebuilt its device, Home
# Assistant deleted our tracker with it, and the Person lost it. Older Home Assistant
# only has ScannerEntity, so fall back to that there.
try:
    from homeassistant.components.device_tracker import BaseScannerEntity as _TrackerBase

    DETACHED = True
except ImportError:  # older Home Assistant
    from homeassistant.components.device_tracker import ScannerEntity as _TrackerBase

    DETACHED = False


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: WifiScanCoordinator = entry.runtime_data
    if DETACHED:
        _detach_from_other_devices(hass, entry)
    async_add_entities(
        WifiPresenceDevice(coordinator, key) for key in entry.options.get(CONF_TRACKED, [])
    )


def _detach_from_other_devices(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Let go of other integrations' devices that older versions got attached to.

    The tracker is unlinked first, so removing our config entry from the device
    (which can delete the device) can never take the tracker, or the Person's
    link to it, down with it.
    """
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        if item.domain != "device_tracker" or item.platform != DOMAIN or not item.device_id:
            continue
        device_id = item.device_id
        own = devices.async_get(device_id)
        # Our own per-tracker devices stay; only let go of other integrations'.
        if own is not None and any(d == DOMAIN for d, _ in own.identifiers):
            continue
        registry.async_update_entity(item.entity_id, device_id=None)
        device = devices.async_get(device_id)
        if device is not None and entry.entry_id in device.config_entries:
            release_device(devices, device, entry.entry_id)


class WifiPresenceDevice(CoordinatorEntity[WifiScanCoordinator], _TrackerBase):
    """One tracked device: WiFi only, Bluetooth only, or both.

    Home when ANY signal has seen it recently (WiFi, Bluetooth, or a linked
    entity). Not home only when all of them have gone quiet.
    """

    # Changes on every scan, so keep them out of the database.
    _unrecorded_attributes = frozenset(
        {"last_seen", "wifi_last_seen", "bluetooth_last_seen"}
    )

    # The tracker is the main thing on its device, and takes the device's name.
    _attr_has_entity_name = True
    _attr_name = None
    _attr_entity_category = None

    def __init__(self, coordinator: WifiScanCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._ble_only = is_radio_key(key)
        self._attr_device_info = tracked_device_info(coordinator, key)
        # WiFi devices keep their old unique id (wifi_presence_<mac>), so nothing
        # changes for trackers that already exist.
        self._attr_unique_id = f"{DOMAIN}_{key}"

    @property
    def available(self) -> bool:
        # A failed scan shouldn't make the tracker "unavailable" (that breaks
        # person entities). Home/away is decided by the signals instead.
        return True

    @property
    def _device(self) -> dict | None:
        return self.coordinator.devices.get(self._key)

    @property
    def source_type(self) -> SourceType:
        return SourceType.BLUETOOTH if self._ble_only else SourceType.ROUTER

    @property
    def is_connected(self) -> bool:
        return self.coordinator.status(self._key)["connected"]

    @property
    def mac_address(self) -> str | None:
        if is_ibeacon_key(self._key):
            return None
        return ble_address(self._key).lower() if is_ble_key(self._key) else self._key

    @property
    def ip_address(self) -> str | None:
        dev = self._device
        return dev.get("ip") if dev else None

    @property
    def hostname(self) -> str | None:
        dev = self._device
        return (dev.get("hostname") or None) if dev else None

    @property
    def extra_state_attributes(self) -> dict:
        status = self.coordinator.status(self._key)
        attrs: dict = {"connected_via": status["sources"]}
        if DETACHED:  # the older base class adds these itself
            if self.ip_address:
                attrs["ip"] = self.ip_address
            if self.mac_address:
                attrs["mac"] = self.mac_address
            if self.hostname:
                attrs["host_name"] = self.hostname
        if status["last_seen"] is not None:
            attrs["last_seen"] = status["last_seen"].isoformat()
        dev = self._device
        if dev:
            for source in (SOURCE_WIFI, SOURCE_BLUETOOTH):
                seen_at = dev["seen"].get(source)
                if seen_at is not None:
                    attrs[f"{source}_last_seen"] = seen_at.isoformat()
        return attrs
