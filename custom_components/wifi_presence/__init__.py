"""WiFi Presence: tracks devices on your WiFi, plus Bluetooth and linked entities."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import CONF_LINKS, CONF_NAMES, CONF_TRACKED, DOMAIN
from .coordinator import WifiScanCoordinator
from .helpers import release_device
from .panel import async_register_panel, async_remove_panel

PLATFORMS = [Platform.DEVICE_TRACKER, Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator = WifiScanCoordinator(hass, entry)
    await coordinator.async_load()
    # Start Bluetooth and linked-entity listening before the first scan so a
    # device that's already visible is counted right away.
    coordinator.async_start()
    entry.async_on_unload(coordinator.async_stop)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _remove_leftover_devices(hass, entry)
    await async_register_panel(hass)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    coordinator: WifiScanCoordinator = entry.runtime_data
    await coordinator.async_save_now()
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    # Keep the page during a reload; drop it when the integration is turned off.
    if unloaded and entry.disabled_by is not None:
        async_remove_panel(hass)
    return unloaded


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


def _our_keys(device: dr.DeviceEntry) -> set[str]:
    return {value for domain, value in device.identifiers if domain == DOMAIN}


def _remove_leftover_devices(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Drop empty devices older versions left behind, and untracked ones."""
    devices = dr.async_get(hass)
    entities = er.async_get(hass)
    tracked = set(entry.options.get(CONF_TRACKED, []))
    for device in dr.async_entries_for_config_entry(devices, entry.entry_id):
        if _our_keys(device) & tracked:
            continue
        if er.async_entries_for_device(entities, device.id, include_disabled_entities=True):
            continue
        release_device(devices, device, entry.entry_id)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: ConfigEntry, device: dr.DeviceEntry
) -> bool:
    """The Delete button on a device: stop tracking it for good."""
    gone = _our_keys(device)
    if gone:
        options = dict(entry.options)
        options[CONF_TRACKED] = [k for k in options.get(CONF_TRACKED, []) if k not in gone]
        for field in (CONF_LINKS, CONF_NAMES):
            options[field] = {
                k: v for k, v in (options.get(field) or {}).items() if k not in gone
            }
        hass.config_entries.async_update_entry(entry, options=options)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    async_remove_panel(hass)
