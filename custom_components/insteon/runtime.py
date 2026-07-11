"""Runtime registry of InsteonStack instances (multi-hub support).

Each config entry owns one InsteonStack (one modem + its DeviceManager).
Because Insteon addresses are factory-unique, device lookups resolve by
address across all stacks, which lets most of the integration remain
address-oriented without threading entry ids everywhere.
"""

from __future__ import annotations

import logging

from pyinsteon.insteon_stack import InsteonStack

_LOGGER = logging.getLogger(__name__)

_STACKS: dict[str, InsteonStack] = {}


def register_stack(entry_id: str) -> InsteonStack:
    """Create and register a stack for a config entry."""
    if entry_id in _STACKS:
        return _STACKS[entry_id]
    stack = InsteonStack(modem_id=entry_id)
    _STACKS[entry_id] = stack
    return stack


def remove_stack(entry_id: str) -> None:
    """Remove a stack from the registry."""
    _STACKS.pop(entry_id, None)


def get_stack(entry_id: str) -> InsteonStack | None:
    """Return the stack for a config entry."""
    return _STACKS.get(entry_id)


def stacks() -> dict[str, InsteonStack]:
    """Return all registered stacks keyed by entry id."""
    return dict(_STACKS)


def first_stack() -> InsteonStack | None:
    """Return the first registered stack.

    Used for modem-scoped operations initiated without a device address
    (e.g. the config panel's modem configuration). Known limitation:
    the frontend panel manages the first hub until it grows a hub
    selector (P5).
    """
    return next(iter(_STACKS.values()), None)


def find_device(address):
    """Return the device with this address from whichever stack owns it."""
    for stack in _STACKS.values():
        device = stack.devices.get(address)
        if device is not None:
            return device
    return None


def stack_for_address(address) -> InsteonStack | None:
    """Return the stack whose DeviceManager holds this address."""
    for stack in _STACKS.values():
        if stack.devices.get(address) is not None:
            return stack
    return None


def modem_address_for(address):
    """Return the owning modem's address for a device address."""
    stack = stack_for_address(address)
    if stack is None or stack.modem is None:
        stack = first_stack()
    if stack is not None and stack.modem is not None:
        return stack.modem.address
    return None


def all_devices():
    """Yield (stack, address, device) across all stacks."""
    for stack in _STACKS.values():
        for address in list(stack.devices):
            yield stack, address, stack.devices[address]


def is_modem(device) -> bool:
    """Return True if the device is any registered stack's modem."""
    return any(
        stack.modem is not None and device is stack.modem
        for stack in _STACKS.values()
    )
