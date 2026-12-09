"""The sidebar page: a scanner-style list of everything that can be tracked."""
from __future__ import annotations

import json
import time
from pathlib import Path

import voluptuous as vol

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .const import CONF_LINKS, CONF_NAMES, CONF_TRACKED, DOMAIN
from .helpers import (
    ble_address,
    ble_key,
    device_name,
    forget_keys,
    is_ble_key,
    is_ibeacon_key,
    is_radio_key,
    is_random_mac,
    parse_ibeacon,
    uses_bluetooth,
)

PANEL_URL = "wifi-presence"
STATIC_URL = f"/{DOMAIN}_static"
_REGISTERED = f"{DOMAIN}_panel_registered"


async def async_register_panel(hass: HomeAssistant) -> None:
    """Add the sidebar page. Static files and commands can only be added once."""
    folder = Path(__file__).parent
    version = await hass.async_add_executor_job(
        lambda: json.loads((folder / "manifest.json").read_text())["version"]
    )
    if not hass.data.get(_REGISTERED):
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL, str(folder / "frontend"), False)]
        )
        for command in (ws_devices, ws_track, ws_rename):
            websocket_api.async_register_command(hass, command)
        hass.data[_REGISTERED] = True
    if PANEL_URL not in hass.data.get("frontend_panels", {}):
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=PANEL_URL,
            webcomponent_name="wifi-presence-panel",
            sidebar_title="WiFi Presence",
            sidebar_icon="mdi:radar",
            module_url=f"{STATIC_URL}/panel.js?v={version}",
            require_admin=True,
        )


@callback
def async_remove_panel(hass: HomeAssistant) -> None:
    if PANEL_URL in hass.data.get("frontend_panels", {}):
        frontend.async_remove_panel(hass, PANEL_URL)


def _entry(hass: HomeAssistant):
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.state is ConfigEntryState.LOADED:
            return entry
    return None


def _heard(hass: HomeAssistant) -> dict[str, object]:
    """{key: latest advert} for every Bluetooth device and iBeacon heard now."""
    if "bluetooth" not in hass.config.components:
        return {}
    try:
        from homeassistant.components import bluetooth

        found: dict[str, object] = {}
        for info in bluetooth.async_discovered_service_info(hass, False):
            found[ble_key(info.address)] = info
            if beacon := parse_ibeacon(info.manufacturer_data):
                found[beacon[0]] = info
        return found
    except Exception:  # noqa: BLE001 - the page still works for WiFi
        return {}


def build_devices(hass: HomeAssistant, entry) -> list[dict]:
    """One row per tracked device, WiFi device found, or Bluetooth device heard."""
    coordinator = entry.runtime_data
    tracked = list(entry.options.get(CONF_TRACKED, []))
    names = entry.options.get(CONF_NAMES) or {}
    heard = _heard(hass)
    # Rotating private addresses can't be tracked by address, so leave them out.
    listed = {ble_key(d["address"]) for d in coordinator.discovered_bluetooth()}
    keys = dict.fromkeys(
        tracked
        + [k for k in coordinator.devices if not is_radio_key(k)]
        + [k for k in heard if k in listed or is_ibeacon_key(k)]
    )
    now = dt_util.utcnow()
    rows = []
    for key in keys:
        dev = coordinator.devices.get(key) or {}
        info = heard.get(key)
        kind = "ibeacon" if is_ibeacon_key(key) else "bluetooth" if is_ble_key(key) else "wifi"
        name = device_name(coordinator, key)
        if not names.get(key) and not dev.get("hostname"):
            advert_name = getattr(info, "name", "") or ""
            if advert_name and advert_name.upper() != getattr(info, "address", "").upper():
                name = advert_name
            elif key not in tracked:
                name = "N/A"
        row = {
            "key": key,
            "type": kind,
            "name": name,
            "custom_name": names.get(key, ""),
            "tracked": key in tracked,
            "connected": None,
            "ip": dev.get("ip"),
            "mac": key if kind == "wifi" else None,
            "random_mac": kind == "wifi" and is_random_mac(key),
            "address": ble_address(key) if kind == "bluetooth" else getattr(info, "address", None),
            "rssi": None,
            "manufacturer": None,
            "data": [],
            "services": [],
            "seen_seconds": None,
            "room": None,
            "distance_ft": None,
        }
        if info is not None:
            row["rssi"] = info.rssi
            row["manufacturer"] = getattr(info, "manufacturer", None)
            row["data"] = [
                f"<{company:04X}> {payload.hex().upper()}"
                for company, payload in (info.manufacturer_data or {}).items()
            ]
            row["services"] = [
                uuid[4:8].upper() if uuid.endswith("-0000-1000-8000-00805f9b34fb") else uuid
                for uuid in (getattr(info, "service_uuids", None) or [])
            ]
            row["seen_seconds"] = max(0, int(time.monotonic() - info.time))
        elif dev.get("seen"):
            row["seen_seconds"] = max(0, int((now - max(dev["seen"].values())).total_seconds()))
        if key in tracked:
            row["connected"] = coordinator.status(key)["connected"]
            if uses_bluetooth(entry, key) and (location := coordinator.location(key)):
                row["room"] = location["area"] or location["scanner"]
                row["distance_ft"] = location["distance_ft"]
        rows.append(row)
    return rows


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/devices"})
@callback
def ws_devices(hass, connection, msg) -> None:
    if (entry := _entry(hass)) is None:
        connection.send_error(msg["id"], "not_ready", "WiFi Presence is still loading")
        return
    connection.send_result(msg["id"], {"devices": build_devices(hass, entry)})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/track",
        vol.Required("key"): str,
        vol.Required("tracked"): bool,
    }
)
@callback
def ws_track(hass, connection, msg) -> None:
    if (entry := _entry(hass)) is None:
        connection.send_error(msg["id"], "not_ready", "WiFi Presence is still loading")
        return
    key = msg["key"]
    options = dict(entry.options)
    tracked = set(options.get(CONF_TRACKED, []))
    if msg["tracked"]:
        # Only things actually on the list can be added.
        if key not in {row["key"] for row in build_devices(hass, entry)}:
            connection.send_error(msg["id"], "unknown_device", "That device isn't listed")
            return
        tracked.add(key)
    else:
        tracked.discard(key)
        forget_keys(hass, entry.entry_id, [key])
        options[CONF_LINKS] = {
            k: v for k, v in (options.get(CONF_LINKS) or {}).items() if k != key
        }
    options[CONF_TRACKED] = sorted(tracked)
    hass.config_entries.async_update_entry(entry, options=options)
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/rename",
        vol.Required("key"): str,
        vol.Required("name"): str,
    }
)
@callback
def ws_rename(hass, connection, msg) -> None:
    if (entry := _entry(hass)) is None:
        connection.send_error(msg["id"], "not_ready", "WiFi Presence is still loading")
        return
    names = dict(entry.options.get(CONF_NAMES) or {})
    name = msg["name"].strip()[:60]
    if name:
        names[msg["key"]] = name
    else:
        names.pop(msg["key"], None)
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_NAMES: names})
    connection.send_result(msg["id"])
