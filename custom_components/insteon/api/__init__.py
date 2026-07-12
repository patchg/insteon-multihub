"""Insteon API interface for the frontend."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from homeassistant.components import panel_custom, websocket_api
from homeassistant.components.frontend import async_panel_exists
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback

from ..const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# Prefer multi-hub patched frontend shipped with this component (honors
# ?config_entry= when HA opens Configure on a specific hub). Fall back to
# the stock PyPI package if the vendored tree is missing.
_VENDORED_FRONTEND = Path(__file__).resolve().parent.parent / "insteon_frontend"


def _frontend_locate_and_build_id(dev_path: str | None):
    """Return (path, build_id, module_filename_pattern)."""
    if dev_path is not None:
        return dev_path, "dev", f"entrypoint.{{build_id}}.js"
    if _VENDORED_FRONTEND.is_dir() and (
        _VENDORED_FRONTEND / "constants.py"
    ).is_file():
        # Multi-hub patched 0.4.0 layout uses entrypoint-{hash}.js
        hash_line = (_VENDORED_FRONTEND / "constants.py").read_text()
        build_id = "mh"
        for line in hash_line.splitlines():
            if "FILE_HASH" in line and "=" in line:
                build_id = line.split("=", 1)[1].strip().strip("'\"")
                break
        return str(_VENDORED_FRONTEND), build_id, "entrypoint-{build_id}.js"
    from insteon_frontend import get_build_id, locate_dir  # noqa: PLC0415

    return locate_dir(), get_build_id(False), "entrypoint.{build_id}.js"
from .aldb import (
    websocket_add_default_links,
    websocket_change_aldb_record,
    websocket_create_aldb_record,
    websocket_get_aldb,
    websocket_load_aldb,
    websocket_notify_on_aldb_status,
    websocket_notify_on_aldb_status_all,
    websocket_reset_aldb,
    websocket_write_aldb,
)
from .config import (
    websocket_add_device_override,
    websocket_get_broken_links,
    websocket_get_config,
    websocket_get_modem_schema,
    websocket_get_unknown_devices,
    websocket_list_hubs,
    websocket_remove_device_override,
    websocket_update_modem_config,
)
from .device import (
    websocket_add_device,
    websocket_add_x10_device,
    websocket_cancel_add_device,
    websocket_get_device,
    websocket_remove_device,
)
from .properties import (
    websocket_change_properties_record,
    websocket_get_properties,
    websocket_load_properties,
    websocket_reset_properties,
    websocket_write_properties,
)
from .scenes import (
    websocket_delete_scene,
    websocket_get_scene,
    websocket_get_scenes,
    websocket_save_scene,
)

URL_BASE = "/insteon_static"


@callback
def async_load_api(hass: HomeAssistant) -> None:
    """Set up the web socket API (idempotent for multi-hub)."""
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("api_loaded"):
        return

    websocket_api.async_register_command(hass, websocket_get_device)
    websocket_api.async_register_command(hass, websocket_add_device)
    websocket_api.async_register_command(hass, websocket_cancel_add_device)

    websocket_api.async_register_command(hass, websocket_get_scenes)
    websocket_api.async_register_command(hass, websocket_get_scene)
    websocket_api.async_register_command(hass, websocket_save_scene)
    websocket_api.async_register_command(hass, websocket_delete_scene)

    websocket_api.async_register_command(hass, websocket_get_aldb)
    websocket_api.async_register_command(hass, websocket_change_aldb_record)
    websocket_api.async_register_command(hass, websocket_create_aldb_record)
    websocket_api.async_register_command(hass, websocket_write_aldb)
    websocket_api.async_register_command(hass, websocket_load_aldb)
    websocket_api.async_register_command(hass, websocket_reset_aldb)
    websocket_api.async_register_command(hass, websocket_add_default_links)
    websocket_api.async_register_command(hass, websocket_notify_on_aldb_status)
    websocket_api.async_register_command(hass, websocket_add_x10_device)
    websocket_api.async_register_command(hass, websocket_remove_device)
    websocket_api.async_register_command(hass, websocket_notify_on_aldb_status_all)

    websocket_api.async_register_command(hass, websocket_get_properties)
    websocket_api.async_register_command(hass, websocket_change_properties_record)
    websocket_api.async_register_command(hass, websocket_write_properties)
    websocket_api.async_register_command(hass, websocket_load_properties)
    websocket_api.async_register_command(hass, websocket_reset_properties)

    websocket_api.async_register_command(hass, websocket_get_config)
    websocket_api.async_register_command(hass, websocket_get_modem_schema)
    websocket_api.async_register_command(hass, websocket_update_modem_config)
    websocket_api.async_register_command(hass, websocket_add_device_override)
    websocket_api.async_register_command(hass, websocket_remove_device_override)
    websocket_api.async_register_command(hass, websocket_get_broken_links)
    websocket_api.async_register_command(hass, websocket_get_unknown_devices)
    websocket_api.async_register_command(hass, websocket_list_hubs)
    domain_data["api_loaded"] = True


async def async_register_insteon_frontend(
    hass: HomeAssistant, dev_path: str | None = None
) -> None:
    """Register the Insteon frontend configuration panel (idempotent).

    Multi-hub boots two config entries in parallel. Without a lock, both can
    pass ``async_panel_exists`` and the second raises on static-path / panel
    registration → ``setup_error`` for that hub until a manual reload.
    """
    domain_data = hass.data.setdefault(DOMAIN, {})
    if domain_data.get("frontend_registered") or async_panel_exists(hass, DOMAIN):
        domain_data["frontend_registered"] = True
        return

    lock = domain_data.setdefault("frontend_lock", asyncio.Lock())
    async with lock:
        if domain_data.get("frontend_registered") or async_panel_exists(hass, DOMAIN):
            domain_data["frontend_registered"] = True
            return

        is_dev = dev_path is not None
        path, build_id, name_pat = _frontend_locate_and_build_id(dev_path)
        module_name = name_pat.format(build_id=build_id)
        try:
            # cache_headers=False so multi-hub frontend patches are not stuck
            # behind long-lived browser caches of entrypoint/chunks after deploy.
            await hass.http.async_register_static_paths(
                [StaticPathConfig(URL_BASE, path, cache_headers=False)]
            )
            await panel_custom.async_register_panel(
                hass=hass,
                frontend_url_path=DOMAIN,
                webcomponent_name="insteon-frontend",
                config_panel_domain=DOMAIN,
                module_url=f"{URL_BASE}/{module_name}",
                embed_iframe=True,
                require_admin=True,
            )
        except Exception as err:  # noqa: BLE001 — already-registered is fine
            # Another entry may have won the race after our check.
            if async_panel_exists(hass, DOMAIN):
                _LOGGER.debug(
                    "Insteon frontend already registered during multi-hub setup: %s",
                    err,
                )
            else:
                raise
        domain_data["frontend_registered"] = True
