"""Small parsing helpers for Bluetooth addresses, keys and IRKs."""
from __future__ import annotations

import base64
import binascii
import re

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import (
    APPLE_MANUFACTURER_ID,
    BLE_KEY_PREFIX,
    CONF_BLUETOOTH,
    CONF_IRK,
    CONF_LINKS,
    CONF_NAMES,
    DOMAIN,
    IBEACON_KEY_PREFIX,
)

_BLE_RE = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$")


def normalize_ble_address(raw: str) -> str | None:
    """Return an upper case AA:BB:CC:DD:EE:FF address, or None if it isn't one."""
    address = raw.strip().upper().replace("-", ":")
    return address if _BLE_RE.match(address) else None


def ble_key(address: str) -> str:
    """Tracked-device key for a Bluetooth-only device."""
    return BLE_KEY_PREFIX + address.lower()


def is_ble_key(key: str) -> bool:
    return key.startswith(BLE_KEY_PREFIX)


def ble_address(key: str) -> str:
    """AA:BB:CC:DD:EE:FF address from a Bluetooth-only key."""
    return key[len(BLE_KEY_PREFIX):].upper()


def is_random_mac(mac: str) -> bool:
    """True for a WiFi 'private' (randomized) MAC: phones make these up per network."""
    try:
        return bool(int(mac[1], 16) & 0x2)
    except (ValueError, IndexError):
        return False


def bluetooth_manufacturers(hass) -> dict[str, str]:
    """{ADDRESS: manufacturer} for Bluetooth devices heard right now, to help tell them apart.

    Empty when Bluetooth isn't set up or doesn't say.
    """
    if "bluetooth" not in hass.config.components:
        return {}
    try:
        from homeassistant.components import bluetooth

        out = {}
        for info in bluetooth.async_discovered_service_info(hass, False):
            maker = getattr(info, "manufacturer", None)
            if maker:
                out[info.address.upper()] = str(maker)
        return out
    except Exception:  # noqa: BLE001 - this is only a hint
        return {}


def parse_irk(raw: str) -> bytes | None:
    """Turn an IRK into 16 bytes. Same formats as HA's Private BLE Device.

    Accepts 32 hex characters (colons, dashes and spaces are ignored), or the
    base64 form that ends in "=". An optional "irk:" prefix is ignored.
    """
    value = raw.strip()
    if value.lower().startswith("irk:"):
        value = value[4:].strip()
    try:
        if value.endswith("="):
            data = bytes(reversed(base64.b64decode(value, validate=True)))
        else:
            cleaned = value.replace(":", "").replace("-", "").replace(" ", "")
            data = binascii.unhexlify(cleaned)
    except (binascii.Error, ValueError):
        return None
    return data if len(data) == 16 else None


def is_resolvable_private(address: str) -> bool:
    """True if a Bluetooth address looks like a rotating private address."""
    try:
        return int(address[:2], 16) & 0xC0 == 0x40
    except ValueError:
        return False


def is_ibeacon_key(key: str) -> bool:
    return key.startswith(IBEACON_KEY_PREFIX)


def is_radio_key(key: str) -> bool:
    """True for devices with no WiFi side at all."""
    return is_ble_key(key) or is_ibeacon_key(key)


def parse_ibeacon(manufacturer_data) -> tuple[str, int] | None:
    """(key, measured power) if the advert is an iBeacon, else None."""
    data = (manufacturer_data or {}).get(APPLE_MANUFACTURER_ID)
    if not data or len(data) < 23 or data[0] != 0x02 or data[1] != 0x15:
        return None
    major = int.from_bytes(data[18:20], "big")
    minor = int.from_bytes(data[20:22], "big")
    power = int.from_bytes(data[22:23], "big", signed=True)
    return f"{IBEACON_KEY_PREFIX}{data[2:18].hex()}_{major}_{minor}", power


def uses_bluetooth(entry, key: str) -> bool:
    """True if this tracked device has any Bluetooth signal."""
    if is_radio_key(key):
        return True
    link = (entry.options.get(CONF_LINKS) or {}).get(key) or {}
    return bool(link.get(CONF_BLUETOOTH) or link.get(CONF_IRK))


def device_name(coordinator, key: str) -> str:
    """Your name for it, else what the network or Bluetooth calls it."""
    names = coordinator.config_entry.options.get(CONF_NAMES) or {}
    if names.get(key):
        return names[key]
    dev = coordinator.devices.get(key)
    if dev and dev.get("hostname"):
        return dev["hostname"]
    if is_ble_key(key):
        return f"Bluetooth {ble_address(key)}"
    if is_ibeacon_key(key):
        uuid, major, minor = key[len(IBEACON_KEY_PREFIX):].split("_")
        return f"iBeacon {uuid[-6:]} {major}/{minor}"
    return f"WiFi {key}"


def release_device(registry, device, entry_id: str) -> None:
    """Let go of a device: delete it if it's only ours, else just unlink us."""
    if set(device.config_entries) <= {entry_id}:
        registry.async_remove_device(device.id)
    else:  # older Home Assistant, device shared with another integration
        registry.async_update_device(device.id, remove_config_entry_id=entry_id)


def forget_keys(hass, entry_id: str, keys) -> None:
    """Delete the device and entities of anything no longer tracked.

    Without this, an untracked device leaves dead entries behind in Home Assistant.
    """
    registry = er.async_get(hass)
    devices = dr.async_get(hass)
    for key in keys:
        for platform, suffix in (
            ("device_tracker", ""),
            ("sensor", "_room"),
            ("sensor", "_distance"),
        ):
            entity_id = registry.async_get_entity_id(
                platform, DOMAIN, f"{DOMAIN}_{key}{suffix}"
            )
            if entity_id:
                registry.async_remove(entity_id)
        for device in dr.async_entries_for_config_entry(devices, entry_id):
            if (DOMAIN, key) in device.identifiers:
                release_device(devices, device, entry_id)
