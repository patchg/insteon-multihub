"""scene_on / scene_off must not fire another hub when a selector misses."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager

import pytest

from custom_components.insteon import runtime, services
from custom_components.insteon.const import SRV_SCENE_OFF, SRV_SCENE_ON
from homeassistant.exceptions import ServiceValidationError

GROUP = 25
ENTRY_A = "entry-a"
ENTRY_B = "entry-b"
HOST_A = "10.1.0.1"
HOST_B = "10.1.0.2"

SERVICES = (
    (SRV_SCENE_ON, "on"),
    (SRV_SCENE_OFF, "off"),
)


class Stack:
    """Fake runtime stack. Records all-link sends made inside modem_context."""

    active: Stack | None = None

    def __init__(self, modem_id: str):
        self.modem_id = modem_id
        self.commands: list[tuple[str, int]] = []

    @contextmanager
    def modem_context(self):
        previous = Stack.active
        Stack.active = self
        try:
            yield
        finally:
            Stack.active = previous


class _Handler:
    kind = ""
    created = 0

    def __init__(self):
        type(self).created += 1

    async def async_send(self, group=None):
        if Stack.active is None:
            raise AssertionError("all-link send ran outside modem_context")
        Stack.active.commands.append((self.kind, group))


class OnHandler(_Handler):
    kind = "on"


class OffHandler(_Handler):
    kind = "off"


class _Call:
    def __init__(self, data: dict):
        self.data = data


class _Entry:
    def __init__(self, entry_id: str, host: str):
        self.entry_id = entry_id
        self.data = {"host": host}


class _Hass:
    def __init__(self, entries: list[_Entry]):
        self.data: dict = {}
        self._entries = entries
        self.config_entries = self
        self.services = self
        self.registered: dict = {}
        self.tasks: list[str | None] = []

    def async_entries(self, _domain):
        return list(self._entries)

    def async_register(self, _domain, service, handler, schema=None):
        self.registered[service] = handler

    def async_create_task(self, coro, name=None):
        # Scene services schedule a status refresh after the all-link.
        # Close it so the test does not run that background work.
        coro.close()
        self.tasks.append(name)


def _reset_handlers() -> None:
    OnHandler.created = 0
    OffHandler.created = 0
    Stack.active = None


def _world(monkeypatch, *, loaded: bool = True):
    _reset_handlers()
    monkeypatch.setattr(services, "SendAllLinkOnCommandHandler", OnHandler)
    monkeypatch.setattr(services, "SendAllLinkOffCommandHandler", OffHandler)

    stacks = {}
    entries = []
    if loaded:
        stacks = {ENTRY_A: Stack(ENTRY_A), ENTRY_B: Stack(ENTRY_B)}
        entries = [_Entry(ENTRY_A, HOST_A), _Entry(ENTRY_B, HOST_B)]
        ordered = [stacks[ENTRY_A], stacks[ENTRY_B]]
    else:
        ordered = []

    monkeypatch.setattr(runtime, "get_stack", lambda entry_id: stacks.get(entry_id))
    monkeypatch.setattr(
        runtime, "first_stack", lambda: ordered[0] if ordered else None
    )

    hass = _Hass(entries)
    services.async_setup_services(hass)
    return hass, stacks


def _assert_silent(stacks: dict[str, Stack]) -> None:
    assert OnHandler.created == 0
    assert OffHandler.created == 0
    for stack in stacks.values():
        assert stack.commands == []


@pytest.mark.parametrize(("service_name", "kind"), SERVICES)
def test_unmatched_config_entry_id_raises(monkeypatch, service_name, kind):
    hass, stacks = _world(monkeypatch)
    with pytest.raises(ServiceValidationError) as caught:
        asyncio.run(
            hass.registered[service_name](
                _Call({"group": GROUP, "config_entry_id": "missing"})
            )
        )
    assert str(caught.value) == (
        "No loaded Insteon hub matches config_entry_id='missing' host=None; "
        "not falling back to another hub"
    )
    _assert_silent(stacks)
    assert hass.tasks == []


@pytest.mark.parametrize(("service_name", "kind"), SERVICES)
def test_unmatched_host_raises(monkeypatch, service_name, kind):
    hass, stacks = _world(monkeypatch)
    with pytest.raises(ServiceValidationError) as caught:
        asyncio.run(
            hass.registered[service_name](
                _Call({"group": GROUP, "host": "10.9.9.9"})
            )
        )
    assert str(caught.value) == (
        "No loaded Insteon hub matches config_entry_id=None host='10.9.9.9'; "
        "not falling back to another hub"
    )
    _assert_silent(stacks)
    assert hass.tasks == []


@pytest.mark.parametrize(("service_name", "kind"), SERVICES)
def test_valid_config_entry_id_selects_that_hub(monkeypatch, service_name, kind):
    hass, stacks = _world(monkeypatch)
    asyncio.run(
        hass.registered[service_name](
            _Call({"group": GROUP, "config_entry_id": ENTRY_B})
        )
    )
    assert stacks[ENTRY_B].commands == [(kind, GROUP)]
    assert stacks[ENTRY_A].commands == []
    assert hass.tasks


@pytest.mark.parametrize(("service_name", "kind"), SERVICES)
def test_valid_host_selects_that_hub(monkeypatch, service_name, kind):
    hass, stacks = _world(monkeypatch)
    asyncio.run(
        hass.registered[service_name](_Call({"group": GROUP, "host": HOST_B}))
    )
    assert stacks[ENTRY_B].commands == [(kind, GROUP)]
    assert stacks[ENTRY_A].commands == []
    assert hass.tasks


@pytest.mark.parametrize(("service_name", "kind"), SERVICES)
def test_omitted_selector_defaults_to_first_hub(monkeypatch, service_name, kind):
    hass, stacks = _world(monkeypatch)
    asyncio.run(hass.registered[service_name](_Call({"group": GROUP})))
    assert stacks[ENTRY_A].commands == [(kind, GROUP)]
    assert stacks[ENTRY_B].commands == []


@pytest.mark.parametrize(("service_name", "kind"), SERVICES)
def test_empty_selector_defaults_to_first_hub(monkeypatch, service_name, kind):
    hass, stacks = _world(monkeypatch)
    asyncio.run(
        hass.registered[service_name](
            _Call({"group": GROUP, "config_entry_id": "", "host": ""})
        )
    )
    assert stacks[ENTRY_A].commands == [(kind, GROUP)]
    assert stacks[ENTRY_B].commands == []


@pytest.mark.parametrize(("service_name", "kind"), SERVICES)
def test_unmatched_entry_id_uses_matching_host(monkeypatch, service_name, kind):
    hass, stacks = _world(monkeypatch)
    asyncio.run(
        hass.registered[service_name](
            _Call(
                {
                    "group": GROUP,
                    "config_entry_id": "not-loaded",
                    "host": HOST_B,
                }
            )
        )
    )
    assert stacks[ENTRY_B].commands == [(kind, GROUP)]
    assert stacks[ENTRY_A].commands == []


@pytest.mark.parametrize(("service_name", "kind"), SERVICES)
def test_no_loaded_hub_without_selector_sends_nothing(monkeypatch, service_name, kind):
    hass, stacks = _world(monkeypatch, loaded=False)
    asyncio.run(hass.registered[service_name](_Call({"group": GROUP})))
    _assert_silent(stacks)
    assert hass.tasks == []
