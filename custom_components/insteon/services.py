"""Utilities used by insteon component."""

from __future__ import annotations

import asyncio
from contextlib import suppress
import logging

from pyinsteon.address import Address
from pyinsteon.managers.link_manager import (
    async_enter_linking_mode,
    async_enter_unlinking_mode,
)
from pyinsteon.handlers.send_all_link_off import SendAllLinkOffCommandHandler
from pyinsteon.handlers.send_all_link_on import SendAllLinkOnCommandHandler
from pyinsteon.managers.x10_manager import (
    async_x10_all_lights_off,
    async_x10_all_lights_on,
    async_x10_all_units_off,
)
from pyinsteon.x10_address import create as create_x10_address

from homeassistant.const import (
    CONF_ADDRESS,
    CONF_ENTITY_ID,
    CONF_PLATFORM,
    ENTITY_MATCH_ALL,
)
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
    dispatcher_send,
)
from homeassistant.helpers.service import async_register_admin_service

from . import runtime
from .const import (
    CONF_CAT,
    CONF_DIM_STEPS,
    CONF_HOUSECODE,
    CONF_SUBCAT,
    CONF_UNITCODE,
    DOMAIN,
    SIGNAL_ADD_DEFAULT_LINKS,
    SIGNAL_ADD_DEVICE_OVERRIDE,
    SIGNAL_ADD_X10_DEVICE,
    SIGNAL_LOAD_ALDB,
    SIGNAL_PRINT_ALDB,
    SIGNAL_REMOVE_DEVICE_OVERRIDE,
    SIGNAL_REMOVE_ENTITY,
    SIGNAL_REMOVE_HA_DEVICE,
    SIGNAL_REMOVE_INSTEON_DEVICE,
    SIGNAL_REMOVE_X10_DEVICE,
    SIGNAL_SAVE_DEVICES,
    SRV_ADD_ALL_LINK,
    SRV_ADD_DEFAULT_LINKS,
    SRV_ALL_LINK_GROUP,
    SRV_ALL_LINK_MODE,
    SRV_CONTROLLER,
    SRV_DEL_ALL_LINK,
    SRV_HOUSECODE,
    SRV_LOAD_ALDB,
    SRV_LOAD_DB_RELOAD,
    SRV_PRINT_ALDB,
    SRV_PRINT_IM_ALDB,
    SRV_REFRESH_DEVICE_STATUS,
    SRV_SCENE_OFF,
    SRV_SCENE_ON,
    SRV_X10_ALL_LIGHTS_OFF,
    SRV_X10_ALL_LIGHTS_ON,
    SRV_X10_ALL_UNITS_OFF,
)
from .schemas import (
    ADD_ALL_LINK_SCHEMA,
    ADD_DEFAULT_LINKS_SCHEMA,
    DEL_ALL_LINK_SCHEMA,
    LOAD_ALDB_SCHEMA,
    PRINT_ALDB_SCHEMA,
    TRIGGER_SCENE_SCHEMA,
    X10_HOUSECODE_SCHEMA,
)
from .utils import print_aldb_to_log

_LOGGER = logging.getLogger(__name__)


@callback
def async_setup_services(hass: HomeAssistant) -> None:  # noqa: C901
    """Register services used by insteon component (once per HA process)."""

    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("services_registered"):
        return

    save_lock = asyncio.Lock()

    async def async_srv_add_all_link(service: ServiceCall) -> None:
        """Add an INSTEON All-Link between two devices."""
        group = service.data[SRV_ALL_LINK_GROUP]
        mode = service.data[SRV_ALL_LINK_MODE]
        link_mode = mode.lower() == SRV_CONTROLLER
        with runtime.first_stack().modem_context():
            await async_enter_linking_mode(link_mode, group)

    async def async_srv_del_all_link(service: ServiceCall) -> None:
        """Delete an INSTEON All-Link between two devices."""
        group = service.data.get(SRV_ALL_LINK_GROUP)
        with runtime.first_stack().modem_context():
            await async_enter_unlinking_mode(group)

    async def async_srv_load_aldb(service: ServiceCall) -> None:
        """Load the device All-Link database."""
        entity_id = service.data[CONF_ENTITY_ID]
        reload = service.data[SRV_LOAD_DB_RELOAD]
        if entity_id.lower() == ENTITY_MATCH_ALL:
            await async_srv_load_aldb_all(reload)
        else:
            signal = f"{entity_id}_{SIGNAL_LOAD_ALDB}"
            async_dispatcher_send(hass, signal, reload)

    async def async_srv_load_aldb_all(reload):
        """Load the All-Link database for all devices."""
        # Cannot be done concurrently due to issues with the underlying protocol.
        for stack, _address, device in runtime.all_devices():
            if not runtime.is_modem(device) and device.cat != 0x03:
                with stack.modem_context():
                    await device.aldb.async_load(refresh=reload)
                await async_srv_save_devices()

    async def async_srv_save_devices():
        """Write the Insteon device configuration to file."""
        async with save_lock:
            _LOGGER.debug("Saving Insteon devices")
            for stack in runtime.stacks().values():
                await stack.async_save(hass.config.config_dir)

    def print_aldb(service: ServiceCall) -> None:
        """Print the All-Link Database for a device."""
        # For now this sends logs to the log file.
        # Future direction is to create an INSTEON control panel.
        entity_id = service.data[CONF_ENTITY_ID]
        signal = f"{entity_id}_{SIGNAL_PRINT_ALDB}"
        dispatcher_send(hass, signal)

    def print_im_aldb(service: ServiceCall) -> None:
        """Print the All-Link Database for a device."""
        # For now this sends logs to the log file.
        # Future direction is to create an INSTEON control panel.
        print_aldb_to_log(runtime.first_stack().modem.aldb)

    async def async_srv_x10_all_units_off(service: ServiceCall) -> None:
        """Send the X10 All Units Off command."""
        housecode = service.data.get(SRV_HOUSECODE)
        with runtime.first_stack().modem_context():
            await async_x10_all_units_off(housecode)

    async def async_srv_x10_all_lights_off(service: ServiceCall) -> None:
        """Send the X10 All Lights Off command."""
        housecode = service.data.get(SRV_HOUSECODE)
        with runtime.first_stack().modem_context():
            await async_x10_all_lights_off(housecode)

    async def async_srv_x10_all_lights_on(service: ServiceCall) -> None:
        """Send the X10 All Lights On command."""
        housecode = service.data.get(SRV_HOUSECODE)
        with runtime.first_stack().modem_context():
            await async_x10_all_lights_on(housecode)

    def _stack_for_modem_service(service: ServiceCall):
        """Resolve the stack for scene_on / scene_off.

        No selector keeps the first loaded hub. An explicit config_entry_id
        or host that matches nothing raises and does not fall back. A loaded
        entry id wins; host is used when the entry id was omitted or is not
        loaded.
        """
        raw_entry_id = service.data.get("config_entry_id")
        raw_host = service.data.get("host")
        # Empty values are omitted, matching the documented default.
        entry_id = raw_entry_id or None
        host = raw_host or None
        if entry_id:
            stack = runtime.get_stack(entry_id)
            if stack is not None:
                return stack
        if host:
            for entry in hass.config_entries.async_entries(DOMAIN):
                if entry.data.get("host") == host:
                    stack = runtime.get_stack(entry.entry_id)
                    if stack is not None:
                        return stack
        if entry_id or host:
            raise ServiceValidationError(
                "No loaded Insteon hub matches "
                f"config_entry_id={raw_entry_id!r} host={raw_host!r}; "
                "not falling back to another hub"
            )
        return runtime.first_stack()

    async def _async_trigger_all_link(
        service: ServiceCall, *, turn_on: bool
    ) -> None:
        """Fire modem all-link ON/OFF without blocking on post-scene status.

        pyinsteon's ``async_trigger_scene_*`` waits to status-poll every
        responder after the all-link. On Hub 2 / RF that often hangs for
        ~2 minutes. Toggle scripts use ``mode: single``, so a second tap
        (OFF) is ignored while the first call is still stuck — looking
        like "scene won't turn off".

        We send the all-link immediately (under the per-modem command lock),
        return, then refresh responder status in the background with a
        short per-device timeout.
        """
        group = service.data.get(SRV_ALL_LINK_GROUP)
        stack = _stack_for_modem_service(service)
        if stack is None:
            _LOGGER.error(
                "No Insteon stack available for scene_%s",
                "on" if turn_on else "off",
            )
            return

        handler = (
            SendAllLinkOnCommandHandler()
            if turn_on
            else SendAllLinkOffCommandHandler()
        )

        async with runtime.stack_command_lock(stack):
            with stack.modem_context():
                result = await handler.async_send(group=group)
        _LOGGER.debug(
            "Insteon scene group %s %s on %s -> %s",
            group,
            "ON" if turn_on else "OFF",
            entry_host_label(service, stack),
            result,
        )

        hass.async_create_task(
            _async_refresh_scene_devices(stack, group),
            name=f"insteon-scene-status-{group}-{'on' if turn_on else 'off'}",
        )

    def entry_host_label(service: ServiceCall, stack) -> str:
        return (
            service.data.get("host")
            or service.data.get("config_entry_id")
            or getattr(stack, "modem_id", "?")
        )

    async def _async_refresh_scene_devices(stack, group: int) -> None:
        """Best-effort status refresh for devices linked to a scene group."""
        await asyncio.sleep(1.5)
        devices = stack.devices
        modem = devices.modem
        if modem is None:
            return
        # Prefer responders listed in the modem ALDB for this group.
        targets: list = []
        try:
            for rec in modem.aldb.find(
                group=group, is_controller=True, in_use=True
            ):
                device = devices.get(rec.target)
                if device is not None and device is not modem:
                    targets.append(device)
        except Exception:  # noqa: BLE001
            targets = []
        if not targets:
            # Fallback: all non-battery devices on this stack.
            targets = [
                devices[addr]
                for addr in list(devices)
                if devices[addr] is not modem
                and not getattr(devices[addr], "is_battery", False)
            ]
        for device in targets:
            try:
                async with runtime.modem_command_lock(device.address):
                    with stack.modem_context():
                        with suppress(AttributeError, asyncio.TimeoutError):
                            await asyncio.wait_for(device.async_status(), timeout=8)
            except Exception:  # noqa: BLE001 — never fail the background job
                _LOGGER.debug(
                    "Scene status refresh failed for %s",
                    getattr(device, "address", device),
                    exc_info=True,
                )

    async def async_srv_scene_on(service: ServiceCall) -> None:
        """Trigger an INSTEON scene ON on a specific hub (or first hub)."""
        await _async_trigger_all_link(service, turn_on=True)

    async def async_srv_scene_off(service: ServiceCall) -> None:
        """Trigger an INSTEON scene OFF on a specific hub (or first hub)."""
        await _async_trigger_all_link(service, turn_on=False)

    async def async_srv_refresh_device_status(service: ServiceCall) -> None:
        """Query current on/off/level status from every non-battery Insteon device.

        Used after hub scenes or wall control when HA entity state has drifted.
        Runs sequentially (protocol is not concurrent-safe). May take a minute
        on a large network.
        """
        count = 0
        errors = 0
        for stack, address, device in runtime.all_devices():
            if runtime.is_modem(device):
                continue
            if getattr(device, "is_battery", False):
                continue
            try:
                with stack.modem_context():
                    with suppress(AttributeError):
                        await device.async_status()
                        count += 1
            except Exception:  # noqa: BLE001 — one failed device must not abort all
                errors += 1
                _LOGGER.warning(
                    "Failed to refresh status for Insteon device %s", address
                )
        _LOGGER.info(
            "Insteon status refresh finished: %s devices queried, %s errors",
            count,
            errors,
        )

    @callback
    def async_add_default_links(service: ServiceCall) -> None:
        """Add the default All-Link entries to a device."""
        entity_id = service.data[CONF_ENTITY_ID]
        signal = f"{entity_id}_{SIGNAL_ADD_DEFAULT_LINKS}"
        async_dispatcher_send(hass, signal)

    async def async_add_device_override(override):
        """Remove an Insten device and associated entities."""
        address = Address(override[CONF_ADDRESS])
        await async_remove_ha_device(address)
        stack = runtime.stack_for_address(address) or runtime.first_stack()
        stack.devices.set_id(address, override[CONF_CAT], override[CONF_SUBCAT], 0)
        await async_srv_save_devices()

    async def async_remove_device_override(address):
        """Remove an Insten device and associated entities."""
        address = Address(address)
        await async_remove_ha_device(address)
        stack = runtime.stack_for_address(address) or runtime.first_stack()
        stack.devices.set_id(address, None, None, None)
        with stack.modem_context():
            await stack.devices.async_identify_device(address)
        await async_srv_save_devices()

    @callback
    def async_add_x10_device(x10_config):
        """Add X10 device."""
        housecode = x10_config[CONF_HOUSECODE]
        unitcode = x10_config[CONF_UNITCODE]
        platform = x10_config[CONF_PLATFORM]
        steps = x10_config.get(CONF_DIM_STEPS, 22)
        x10_type = "on_off"
        if platform == "light":
            x10_type = "dimmable"
        elif platform == "binary_sensor":
            x10_type = "sensor"
        _LOGGER.debug(
            "Adding X10 device to Insteon: %s %d %s", housecode, unitcode, x10_type
        )
        # This must be run in the event loop
        runtime.first_stack().devices.add_x10_device(
            housecode, unitcode, x10_type, steps
        )

    async def async_remove_x10_device(housecode, unitcode):
        """Remove an X10 device and associated entities."""
        address = create_x10_address(housecode, unitcode)
        stack = runtime.stack_for_address(address) or runtime.first_stack()
        stack.devices.pop(address)
        await async_remove_ha_device(address)

    async def async_remove_ha_device(address: Address, remove_all_refs: bool = False):
        """Remove the device and all entities from hass."""
        signal = f"{address.id}_{SIGNAL_REMOVE_ENTITY}"
        async_dispatcher_send(hass, signal)
        dev_registry = dr.async_get(hass)
        device = dev_registry.async_get_device(identifiers={(DOMAIN, str(address))})
        if device:
            dev_registry.async_remove_device(device.id)

    async def async_remove_insteon_device(
        address: Address, remove_all_refs: bool = False
    ):
        """Remove the underlying Insteon device from the network."""
        stack = runtime.stack_for_address(address) or runtime.first_stack()
        with stack.modem_context():
            await stack.devices.async_remove_device(
                address=address, force=False, remove_all_refs=remove_all_refs
            )
        await async_srv_save_devices()

    async_register_admin_service(
        hass,
        DOMAIN,
        SRV_ADD_ALL_LINK,
        async_srv_add_all_link,
        schema=ADD_ALL_LINK_SCHEMA,
    )
    async_register_admin_service(
        hass,
        DOMAIN,
        SRV_DEL_ALL_LINK,
        async_srv_del_all_link,
        schema=DEL_ALL_LINK_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN, SRV_LOAD_ALDB, async_srv_load_aldb, schema=LOAD_ALDB_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SRV_PRINT_ALDB, print_aldb, schema=PRINT_ALDB_SCHEMA
    )
    hass.services.async_register(DOMAIN, SRV_PRINT_IM_ALDB, print_im_aldb, schema=None)
    hass.services.async_register(
        DOMAIN,
        SRV_X10_ALL_UNITS_OFF,
        async_srv_x10_all_units_off,
        schema=X10_HOUSECODE_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SRV_X10_ALL_LIGHTS_OFF,
        async_srv_x10_all_lights_off,
        schema=X10_HOUSECODE_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN,
        SRV_X10_ALL_LIGHTS_ON,
        async_srv_x10_all_lights_on,
        schema=X10_HOUSECODE_SCHEMA,
    )
    hass.services.async_register(
        DOMAIN, SRV_SCENE_ON, async_srv_scene_on, schema=TRIGGER_SCENE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SRV_SCENE_OFF, async_srv_scene_off, schema=TRIGGER_SCENE_SCHEMA
    )
    hass.services.async_register(
        DOMAIN, SRV_REFRESH_DEVICE_STATUS, async_srv_refresh_device_status, schema=None
    )

    async_register_admin_service(
        hass,
        DOMAIN,
        SRV_ADD_DEFAULT_LINKS,
        async_add_default_links,
        schema=ADD_DEFAULT_LINKS_SCHEMA,
    )
    async_dispatcher_connect(hass, SIGNAL_SAVE_DEVICES, async_srv_save_devices)
    async_dispatcher_connect(
        hass, SIGNAL_ADD_DEVICE_OVERRIDE, async_add_device_override
    )
    async_dispatcher_connect(
        hass, SIGNAL_REMOVE_DEVICE_OVERRIDE, async_remove_device_override
    )
    async_dispatcher_connect(hass, SIGNAL_ADD_X10_DEVICE, async_add_x10_device)
    async_dispatcher_connect(hass, SIGNAL_REMOVE_X10_DEVICE, async_remove_x10_device)
    async_dispatcher_connect(hass, SIGNAL_REMOVE_HA_DEVICE, async_remove_ha_device)
    async_dispatcher_connect(
        hass, SIGNAL_REMOVE_INSTEON_DEVICE, async_remove_insteon_device
    )
    domain_data["services_registered"] = True
    _LOGGER.debug("Insteon Services registered")
