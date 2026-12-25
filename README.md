# Insteon Multi-Hub (Home Assistant custom component)

Custom Home Assistant integration that **replaces** the core `insteon` integration and supports **multiple Insteon modems/hubs** (one config entry per hub).

Requires a multi-modem **pyinsteon** fork:

- https://github.com/patchg/pyinsteon/tree/feat/multi-modem

## Features

- One HA config entry per Hub/PLM
- Per-hub device cache (`insteon_devices_<entry_id>.json`)
- Device commands routed to the correct modem (address ownership)
- Entity `via_device` points at the owning hub
- Dual-hub cold boot stabilized (serialized domain setup + modem connect)
- Configure panel honors HA’s `?config_entry=` (iframe reads parent URL) so each hub shows its own devices
- Configure panel **back** path returns to the multi-hub integrations screen
- Per-modem command lock so multi-entity HA scenes serialize safely
- `insteon.scene_on` / `scene_off` accept `config_entry_id` and/or `host` for non-first hubs
- Scene services fire all-link immediately; status refresh runs in the background (no multi-minute hang)
- Vendored multi-hub frontend under `insteon_frontend/`

## Limitations

- Modem-scoped ops without a hub selector still default to the **first** loaded hub
- Concurrent multi-light control is sequential **per hub** (Hub 2 / protocol constraint)
- RF devices can be slow or flaky; that is environmental, not multi-hub routing
- **Overlapping domains are unsupported.** Each hub must own an isolated powerline and RF domain (separate buildings, out of RF range, each device linked to only one hub). Two hubs on the same powerline or in RF range of each other, or the same device linked to both, is a known-bad configuration: both stacks query and read ALDBs, and a device with controller links to both hubs sends cleanup directs to both. That extra traffic has no back-off and degrades the mesh.
- **Insteon Hub 3 (BC01) beta is not supported** — no local HTTP for third-party controllers. Use Hub 2 (2245) or a PLM.
- On Core 2026.9+, schema serialization uses `probatio` (`voluptuous-serialize` is no longer installed). Older cores fall back to `voluptuous_serialize`.

## Install (Home Assistant OS / Green)

1. Copy `custom_components/insteon` into `/config/custom_components/insteon`.
2. Confirm `manifest.json` points at your pyinsteon multi-modem commit/branch.
3. Restart Home Assistant.
4. If a core Insteon entry exists, note its settings; the custom component shadows core domain `insteon`.
5. Add hubs via **Settings → Devices & services → Add integration → Insteon (Multi-Hub)**.

### Example with SSH

```bash
# from this repo root
tar czf - custom_components/insteon | ssh hassio@homeassistant.local 'sudo tar xzf - -C /config'
```

## Requirements

See `custom_components/insteon/manifest.json`. Typical pins:

```
pyinsteon @ git+https://github.com/patchg/pyinsteon.git@multi-modem-2026.12.1
insteon-frontend-home-assistant==0.6.2  # fallback if vendored frontend missing
```

- **pyinsteon multi-modem tag:** https://github.com/patchg/pyinsteon/releases/tag/multi-modem-2026.12.1  
- HA installs that dependency automatically when the custom component loads (needs outbound GitHub access).

This repo ships a **vendored** multi-hub frontend; HA serves that in preference to the PyPI package when present.

## License / upstream

Based on Home Assistant’s core `insteon` integration and [pyinsteon](https://github.com/pyinsteon/pyinsteon). Not affiliated with Insteon/SmartLabs.

## Version

See `custom_components/insteon/manifest.json` (`version` field). Current: **2026.12.1** (pyinsteon `multi-modem-2026.12.1`, rebased onto 1.8.1).
