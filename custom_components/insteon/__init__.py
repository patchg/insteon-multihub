"""Support for INSTEON Modems (PLM and Hub) - multi-hub fork."""

from __future__ import annotations

import asyncio
from contextlib import suppress
import logging

from pyinsteon.constants import ReadWriteMode

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PLATFORM, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr

from . import api, runtime
from .const import (
    CONF_CAT,
    CONF_DEV_PATH,
    CONF_DIM_STEPS,
    CONF_HOUSECODE,
    CONF_OVERRIDE,
    CONF_SUBCAT,
    CONF_UNITCODE,
    CONF_X10,
    DOMAIN,
    INSTEON_PLATFORMS,
)
from .services import async_setup_services
from .utils import (
    add_insteon_events,
    get_device_platforms,
    register_new_device_callback,
)

_LOGGER = logging.getLogger(__name__)


async def async_get_device_config(hass, config_entry, stack):
    """Initiate the connection and services."""
    devices = stack.devices
    # Make a copy of addresses due to edge case where the list of devices could
    # change during status update
    # Cannot be done concurrently due to issues with the underlying protocol.
    for address in list(devices):
        if devices[address].is_battery:
            continue
        with suppress(AttributeError):
            await devices[address].async_status()

    load_aldb = 2 if devices.modem.aldb.read_write_mode == ReadWriteMode.UNKNOWN else 1
    await stack.async_load(id_devices=1, load_modem_aldb=load_aldb)
    for addr in list(devices):
        device = devices[addr]
        flags = True
        for name in device.operating_flags:
            if not device.operating_flags[name].is_loaded:
                flags = False
                break
        if flags:
            for name in device.properties:
                if not device.properties[name].is_loaded:
                    flags = False
                    break

        # Cannot be done concurrently due to issues with the underlying protocol.
        if not device.aldb.is_loaded or not flags:
            await device.async_read_config()

    await stack.async_save(workdir=hass.config.config_dir)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up an Insteon entry.

    Multi-hub: HA starts each config entry concurrently. Domain-shared
    registration (frontend panel, static paths, services) and modem connect
    must be serialized/idempotent or the second hub fails with setup_error
    until a manual reload.
    """
    domain_data = hass.data.setdefault(DOMAIN, {})
    setup_lock: asyncio.Lock = domain_data.setdefault(
        "setup_lock", asyncio.Lock()
    )
    connect_lock: asyncio.Lock = domain_data.setdefault(
        "connect_lock", asyncio.Lock()
    )

    _LOGGER.info(
        "Setting up Insteon entry %s (%s)",
        entry.title,
        entry.entry_id[-6:],
    )

    try:
        # Shared once-per-process pieces under a lock (TOCTOU-safe).
        async with setup_lock:
            api.async_load_api(hass)
            await api.async_register_insteon_frontend(
                hass, entry.options.get(CONF_DEV_PATH) or None
            )
            async_setup_services(hass)

        stack = runtime.register_stack(entry.entry_id)
        entry.runtime_data = stack
        devices = stack.devices

        if not devices.modem:
            try:
                # Serialize modem connect across hubs: concurrent
                # get_configuration / outbound registration has hung or
                # raced on multi-hub cold boot.
                async with connect_lock:
                    await asyncio.wait_for(
                        stack.async_connect(**entry.data), timeout=60
                    )
            except (ConnectionError, TimeoutError, asyncio.TimeoutError) as exception:
                _LOGGER.error(
                    "Could not connect to Insteon modem for %s (%s): %s",
                    entry.title,
                    entry.data.get("host") or entry.data.get("device"),
                    exception,
                )
                runtime.remove_stack(entry.entry_id)
                raise ConfigEntryNotReady(
                    f"Could not connect to Insteon modem ({entry.title})"
                ) from exception

        async def _close_connection(*args):
            await stack.async_close()

        entry.async_on_unload(
            hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _close_connection)
        )

        # Load device cache one hub at a time (shared protocol path).
        async with connect_lock:
            await stack.async_load(
                workdir=hass.config.config_dir, id_devices=0, load_modem_aldb=0
            )

        for device_override in entry.options.get(CONF_OVERRIDE, []):
            # Override the device default capabilities for a specific address
            address = device_override.get("address")
            if not devices.get(address):
                cat = device_override[CONF_CAT]
                subcat = device_override[CONF_SUBCAT]
                devices.set_id(address, cat, subcat, 0)

        for device in entry.options.get(CONF_X10, []):
            housecode = device.get(CONF_HOUSECODE)
            unitcode = device.get(CONF_UNITCODE)
            x10_type = "on_off"
            steps = device.get(CONF_DIM_STEPS, 22)
            if device.get(CONF_PLATFORM) == "light":
                x10_type = "dimmable"
            elif device.get(CONF_PLATFORM) == "binary_sensor":
                x10_type = "sensor"
            _LOGGER.debug(
                "Adding X10 device to Insteon: %s %d %s",
                housecode,
                unitcode,
                x10_type,
            )
            device = devices.add_x10_device(housecode, unitcode, x10_type, steps)

        if devices.modem is None:
            runtime.remove_stack(entry.entry_id)
            raise ConfigEntryNotReady(
                f"Insteon modem missing after connect ({entry.title})"
            )

        create_insteon_device(hass, devices.modem, entry.entry_id)

        await hass.config_entries.async_forward_entry_setups(entry, INSTEON_PLATFORMS)

        for address in devices:
            device = devices[address]
            platforms = get_device_platforms(device)
            add_insteon_events(hass, device)
            if not platforms:
                create_insteon_device(hass, device, entry.entry_id)

        _LOGGER.info(
            "Insteon entry %s ready: modem=%s devices=%s",
            entry.entry_id[-6:],
            devices.modem.address if devices.modem else None,
            len(devices),
        )
        register_new_device_callback(hass, stack)

        entry.async_create_background_task(
            hass,
            async_get_device_config(hass, entry, stack),
            f"insteon-get-device-config-{entry.entry_id}",
        )

        return True
    except ConfigEntryNotReady:
        raise
    except Exception as err:
        # Never leave a second hub in permanent setup_error for a transient
        # multi-hub race — surface as retryable NotReady with full context.
        _LOGGER.exception(
            "Unexpected error setting up Insteon entry %s (%s)",
            entry.title,
            entry.entry_id,
        )
        runtime.remove_stack(entry.entry_id)
        raise ConfigEntryNotReady(
            f"Insteon setup failed for {entry.title}: {err}"
        ) from err


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload an Insteon entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(
        entry, INSTEON_PLATFORMS
    )
    stack = runtime.get_stack(entry.entry_id)
    if stack is not None:
        with suppress(Exception):
            await stack.async_close()
        runtime.remove_stack(entry.entry_id)
    return unload_ok


def create_insteon_device(hass, device, config_entry_id):
    """Create an Insteon device."""
    device_registry = dr.async_get(hass)
    device_registry.async_get_or_create(
        config_entry_id=config_entry_id,  # entry.entry_id,
        identifiers={(DOMAIN, str(device.address))},
        manufacturer="SmartLabs, Inc",
        name=f"{device.description} {device.address}",
        model=f"{device.model} ({device.cat!r}, 0x{device.subcat:02x})",
        sw_version=f"{device.firmware:02x} Engine Version: {device.engine_version}",
    )
