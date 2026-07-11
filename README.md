# Insteon Multi-Hub (Home Assistant custom component)

Custom Home Assistant integration that **replaces** the core `insteon` integration and supports **multiple Insteon modems/hubs** (one config entry per hub).

Requires a multi-modem **pyinsteon** fork:

- https://github.com/patchg/pyinsteon/tree/feat/multi-modem

## Features

- One HA config entry per Hub/PLM
- Per-hub device cache (`insteon_devices_<entry_id>.json`)
- Device commands routed to the correct modem (address ownership)
- Entity `via_device` points at the owning hub

## Limitations

- Insteon config panel / linking / X10 broadcasts / scenes target the **first** loaded hub until a hub selector is added
- Avoid simultaneous modem ALDB / linking ops on two hubs
- **Insteon Hub 3 (BC01) beta is not supported** — Insteon documents that the local HTTP interface is unavailable for third-party controllers (including Home Assistant). Use Hub 2 (2245) or a PLM.

## Install (Home Assistant OS / Green)

1. Copy `custom_components/insteon` into `/config/custom_components/insteon`.
2. Confirm `manifest.json` points at your pyinsteon multi-modem branch (default: `patchg/pyinsteon@feat/multi-modem`).
3. Restart Home Assistant.
4. If a core Insteon entry exists, note its settings; the custom component shadows core domain `insteon`.
5. Add hubs via **Settings → Devices & services → Add integration → Insteon (Multi-Hub)**.

### Example with SSH

```bash
# from this repo root
scp -r custom_components/insteon root@homeassistant.local:/config/custom_components/
# or for Advanced SSH add-on user hassio + sudo:
# tar czf - custom_components/insteon | ssh hassio@homeassistant.local 'sudo tar xzf - -C /config'
```

## Requirements

See `custom_components/insteon/manifest.json`:

```
pyinsteon @ git+https://github.com/patchg/pyinsteon.git@feat/multi-modem
insteon-frontend-home-assistant==0.6.2
```

## License / upstream

Based on Home Assistant’s core `insteon` integration and [pyinsteon](https://github.com/pyinsteon/pyinsteon). Not affiliated with Insteon/SmartLabs.

## Version

See `custom_components/insteon/manifest.json` (`version` field).
