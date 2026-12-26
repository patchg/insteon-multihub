"""Import insteon services without a Home Assistant install.

``custom_components/insteon/__init__.py`` imports Home Assistant. Stub that
package, then stub the homeassistant modules ``services.py`` and its
imports (const, schemas, utils, ipdb) touch at import time.
"""

from __future__ import annotations

import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _stub_package(name: str, path: Path) -> None:
    if name in sys.modules:
        return
    module = types.ModuleType(name)
    module.__path__ = [str(path)]
    module.__package__ = name
    sys.modules[name] = module


def _ensure(name: str, *, package: bool = False) -> types.ModuleType:
    existing = sys.modules.get(name)
    if existing is not None:
        return existing
    module = types.ModuleType(name)
    module.__package__ = name if package else name.rpartition(".")[0]
    if package:
        module.__path__ = []
    sys.modules[name] = module
    if "." in name:
        parent_name, attr = name.rsplit(".", 1)
        parent = _ensure(parent_name, package=True)
        setattr(parent, attr, module)
    return module


_stub_package("custom_components", ROOT / "custom_components")
_stub_package("custom_components.insteon", ROOT / "custom_components" / "insteon")

const = _ensure("homeassistant.const")


class Platform:
    BINARY_SENSOR = "binary_sensor"
    CLIMATE = "climate"
    COVER = "cover"
    FAN = "fan"
    LIGHT = "light"
    LOCK = "lock"
    SWITCH = "switch"


const.Platform = Platform
const.CONF_ADDRESS = "address"
const.CONF_DEVICE = "device"
const.CONF_ENTITY_ID = "entity_id"
const.CONF_HOST = "host"
const.CONF_PASSWORD = "password"
const.CONF_PLATFORM = "platform"
const.CONF_PORT = "port"
const.CONF_USERNAME = "username"
const.ENTITY_MATCH_ALL = "all"

core = _ensure("homeassistant.core")


def callback(func):
    """Identity stand-in for homeassistant.core.callback."""
    return func


class HomeAssistant:
    pass


class ServiceCall:
    pass


core.callback = callback
core.HomeAssistant = HomeAssistant
core.ServiceCall = ServiceCall

exceptions = _ensure("homeassistant.exceptions")


class ServiceValidationError(Exception):
    """Stand-in for homeassistant.exceptions.ServiceValidationError.

    Accepts the same translation kwargs Home Assistant's constructor takes.
    Tests and services.py share this class because homeassistant is not
    installed in the test environment.
    """

    def __init__(
        self,
        *args,
        translation_domain=None,
        translation_key=None,
        translation_placeholders=None,
    ):
        super().__init__(*args)
        self.translation_domain = translation_domain
        self.translation_key = translation_key
        self.translation_placeholders = translation_placeholders


exceptions.ServiceValidationError = ServiceValidationError

helpers = _ensure("homeassistant.helpers", package=True)
_ensure("homeassistant.helpers.device_registry")


def _noop(*_args, **_kwargs):
    return None


dispatcher = _ensure("homeassistant.helpers.dispatcher")
dispatcher.async_dispatcher_connect = _noop
dispatcher.async_dispatcher_send = _noop
dispatcher.dispatcher_send = _noop

service = _ensure("homeassistant.helpers.service")
service.async_register_admin_service = _noop


def _identity(value):
    return value


config_validation = _ensure("homeassistant.helpers.config_validation")
config_validation.string = _identity
config_validation.entity_id = _identity
config_validation.boolean = _identity

entity_platform = _ensure("homeassistant.helpers.entity_platform")
entity_platform.AddConfigEntryEntitiesCallback = object

_ensure("homeassistant.components", package=True)
_ensure("homeassistant.components.usb")
