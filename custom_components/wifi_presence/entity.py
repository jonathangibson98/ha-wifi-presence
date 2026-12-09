"""Shared device info: every tracked device gets its own Home Assistant device."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo

from .const import DOMAIN
from .helpers import device_name, is_ble_key, is_ibeacon_key, uses_bluetooth


def tracked_device_info(coordinator, key: str) -> DeviceInfo:
    """Identified only by our own key, never by MAC.

    Using a MAC connection would glue the tracker onto another integration's
    device again, which is what used to make trackers disappear.
    """
    if is_ibeacon_key(key):
        model = "iBeacon"
    elif is_ble_key(key):
        model = "Bluetooth device"
    elif uses_bluetooth(coordinator.config_entry, key):
        model = "WiFi + Bluetooth device"
    else:
        model = "WiFi device"
    return DeviceInfo(
        identifiers={(DOMAIN, key)},
        name=device_name(coordinator, key),
        manufacturer="WiFi Presence",
        model=model,
    )
