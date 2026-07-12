"""Web socket API for Insteon scenes."""

from __future__ import annotations

from pyinsteon.constants import ResponseStatus
from pyinsteon.managers.scene_manager import (
    DeviceLinkSchema,
    async_add_or_update_scene,
    async_delete_scene,
    async_get_scene,
    async_get_scenes,
)
import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant

from .. import runtime
from ..const import ID, TYPE


def _scene_to_dict(scene):
    """Return a dictionary mapping of a scene."""
    device_dict = {}
    for addr, links in scene["devices"].items():
        str_addr = str(addr)
        device_dict[str_addr] = []
        for data in links:
            device_dict[str_addr].append(
                {
                    "data1": data.data1,
                    "data2": data.data2,
                    "data3": data.data3,
                    "has_controller": data.has_controller,
                    "has_responder": data.has_responder,
                }
            )
    return {"name": scene["name"], "group": scene["group"], "devices": device_dict}


def _stack_from_msg(msg: dict):
    """Resolve stack for panel scene ops (optional multi-hub selectors)."""
    entry_id = msg.get("config_entry_id")
    modem_address = msg.get("modem_address")
    return runtime.resolve_stack(
        entry_id=entry_id,
        modem_address=modem_address,
        allow_fallback=not bool(entry_id or modem_address),
    )


@websocket_api.websocket_command(
    {
        vol.Required(TYPE): "insteon/scenes/get",
        vol.Optional("config_entry_id"): str,
        vol.Optional("modem_address"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_get_scenes(
    hass: HomeAssistant,
    connection: websocket_api.connection.ActiveConnection,
    msg: dict,
) -> None:
    """Get Insteon scenes for one hub (default: first hub / legacy panel)."""
    stack = _stack_from_msg(msg)
    if stack is None:
        connection.send_result(msg[ID], {})
        return
    with stack.modem_context():
        scenes = await async_get_scenes(work_dir=hass.config.config_dir)
    scenes_dict = {
        scene_num: _scene_to_dict(scene) for scene_num, scene in scenes.items()
    }
    connection.send_result(msg[ID], scenes_dict)


@websocket_api.websocket_command(
    {
        vol.Required(TYPE): "insteon/scene/get",
        vol.Required("scene_id"): int,
        vol.Optional("config_entry_id"): str,
        vol.Optional("modem_address"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_get_scene(
    hass: HomeAssistant,
    connection: websocket_api.connection.ActiveConnection,
    msg: dict,
) -> None:
    """Get an Insteon scene from a specific hub (default first hub)."""
    stack = _stack_from_msg(msg)
    if stack is None:
        connection.send_result(
            msg[ID], {"name": "", "group": msg["scene_id"], "devices": {}}
        )
        return
    with stack.modem_context():
        scene = await async_get_scene(
            scene_num=msg["scene_id"], work_dir=hass.config.config_dir
        )
    connection.send_result(msg[ID], _scene_to_dict(scene))


@websocket_api.websocket_command(
    {
        vol.Required(TYPE): "insteon/scene/save",
        vol.Required("name"): str,
        vol.Required("scene_id"): int,
        vol.Required("links"): DeviceLinkSchema,
        vol.Optional("config_entry_id"): str,
        vol.Optional("modem_address"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_save_scene(
    hass: HomeAssistant,
    connection: websocket_api.connection.ActiveConnection,
    msg: dict,
) -> None:
    """Save an Insteon scene on a specific hub."""
    stack = _stack_from_msg(msg)
    if stack is None:
        connection.send_error(
            msg[ID], "no_modem", "No Insteon modem is configured"
        )
        return

    with stack.modem_context():
        scene_id, result = await async_add_or_update_scene(
            scene_num=msg["scene_id"],
            links=msg["links"],
            name=msg["name"],
            work_dir=hass.config.config_dir,
        )
    await stack.async_save(workdir=hass.config.config_dir)
    connection.send_result(
        msg[ID], {"scene_id": scene_id, "result": result == ResponseStatus.SUCCESS}
    )


@websocket_api.websocket_command(
    {
        vol.Required(TYPE): "insteon/scene/delete",
        vol.Required("scene_id"): int,
        vol.Optional("config_entry_id"): str,
        vol.Optional("modem_address"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_delete_scene(
    hass: HomeAssistant,
    connection: websocket_api.connection.ActiveConnection,
    msg: dict,
) -> None:
    """Delete an Insteon scene on a specific hub."""
    stack = _stack_from_msg(msg)
    if stack is None:
        connection.send_error(
            msg[ID], "no_modem", "No Insteon modem is configured"
        )
        return

    with stack.modem_context():
        result = await async_delete_scene(
            scene_num=msg["scene_id"], work_dir=hass.config.config_dir
        )
    await stack.async_save(workdir=hass.config.config_dir)
    connection.send_result(
        msg[ID],
        {"scene_id": msg["scene_id"], "result": result == ResponseStatus.SUCCESS},
    )
