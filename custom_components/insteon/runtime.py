"""Runtime registry of InsteonStack instances (multi-hub support).

Each config entry owns one InsteonStack (one modem + its DeviceManager).
Because Insteon addresses are factory-unique, device lookups resolve by
address across all stacks, which lets most of the integration remain
address-oriented without threading entry ids everywhere.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging

from pyinsteon.insteon_stack import InsteonStack

_LOGGER = logging.getLogger(__name__)

_STACKS: dict[str, InsteonStack] = {}
# One lock per modem so HA multi-entity scenes (parallel turn_on) serialize
# device control over the Hub/PLM instead of racing command/ACK paths.
_COMMAND_LOCKS: dict[str, asyncio.Lock] = {}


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

    Used only as a last-resort fallback for modem-scoped operations that
    do not specify an entry/modem. Prefer :func:`resolve_stack`.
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


def stack_for_modem_address(modem_address) -> InsteonStack | None:
    """Return the stack whose modem has this Insteon address."""
    if modem_address is None:
        return None
    want = str(modem_address).lower().replace(".", "")
    for stack in _STACKS.values():
        if stack.modem is None:
            continue
        if str(stack.modem.address).lower().replace(".", "") == want:
            return stack
    return None


def resolve_stack(
    *,
    entry_id: str | None = None,
    address=None,
    modem_address=None,
    host: str | None = None,
    allow_fallback: bool = True,
) -> InsteonStack | None:
    """Resolve a stack for multi-hub operations.

    Preference order:
    1. Explicit config entry id (no silent fallback if missing)
    2. Device address ownership
    3. Modem Insteon address
    4. first_stack() only when allow_fallback and no selector was given

    When the caller *explicitly* requests a hub (entry_id / modem_address)
    and that stack is not registered (setup_error / not loaded), return
    None rather than quietly using another hub. Silent fallback is how
    lab Configure/scenes looked like house data.
    """
    explicit = bool(entry_id or modem_address)
    if entry_id:
        stack = get_stack(entry_id)
        if stack is not None:
            return stack
        if explicit:
            return None
    if address is not None:
        stack = stack_for_address(address)
        if stack is not None:
            return stack
    if modem_address is not None:
        stack = stack_for_modem_address(modem_address)
        if stack is not None:
            return stack
        if explicit:
            return None
    if allow_fallback and not explicit:
        return first_stack()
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


def _lock_for_key(key: str) -> asyncio.Lock:
    lock = _COMMAND_LOCKS.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _COMMAND_LOCKS[key] = lock
    return lock


def command_lock_for_address(address) -> asyncio.Lock:
    """Return the per-modem lock used to serialize entity control commands."""
    stack = stack_for_address(address)
    key = stack.modem_id if stack is not None else "_fallback"
    return _lock_for_key(key)


def command_lock_for_stack(stack: InsteonStack | None) -> asyncio.Lock:
    """Return the command lock for a known stack (modem-scoped ops)."""
    if stack is None:
        return _lock_for_key("_fallback")
    return _lock_for_key(stack.modem_id)


@asynccontextmanager
async def modem_command_lock(address) -> AsyncIterator[None]:
    """Serialize outbound control for the modem that owns ``address``.

    Home Assistant fires multi-entity scene/service calls concurrently.
    Hub 2 / pyinsteon command-ACK handling is effectively single-file per
    modem; running many ``async_on``/``async_off`` at once drops ACKs and
    leaves entities wrong. Holding this lock for the duration of one
    device command makes multi-light HA scenes safe (sequential on wire).
    """
    lock = command_lock_for_address(address)
    async with lock:
        yield


@asynccontextmanager
async def stack_command_lock(stack: InsteonStack | None) -> AsyncIterator[None]:
    """Serialize outbound control for an entire stack (all-link scenes)."""
    lock = command_lock_for_stack(stack)
    async with lock:
        yield
