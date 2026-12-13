# EMHASS ↔ Hoymiles bridge

> English translation of [`README.md`](README.md). The Polish README is the
> canonical version for now.

Home Assistant integration connecting **EMHASS** with a **Hoymiles HIT**
inverter (HIT-10L-G3 family) and optional battery balancing. EMHASS remains the
only planner: the bridge translates its plan into verified EMS writes, enforces
write ownership and never lets two mechanisms write at the same time.

> **Status:** 2026-12-13, version `2026.12.13`.
> Repository: <https://github.com/wattcraft-star/emhass-bridge>

## What you get

- a HACS integration: EMS setters with readback confirmation, safety gates,
  an EEPROM write budget and a client for the EMHASS API,
- the Aurora dashboard (18 views) as a **Lovelace strategy** — no YAML copying,
- YAML packages (setters + balancing) installed automatically,
- optional EV charger control (on/off or 6–16 A current regulation),
- a household-load-without-selected-loads sensor (EMHASS input).

## Requirements

**To run the bridge:**
- Home Assistant 2026.10+ with Recorder,
- a Hoymiles inverter ESPHome node running the `ems_guard` firmware
  (`esphome/hoymiles-inverter.yaml`),
- HACS (recommended) or a manual integration install.

**For the full plan and prices:**
- the EMHASS add-on with an API token (`emhass_api_token`),
- the Polish Energy Prices (PEP) adapter.

**Recommended / optional:** Solcast or Forecast.Solar (PV forecast),
Tuya local or OCPP (EV charger), HA energy statistics.

Without EMHASS/PEP the bridge still works read-only (level A).

## Installation

1. **Integration (HACS)**
   - HACS → *Custom repositories* → `https://github.com/wattcraft-star/emhass-bridge`
     (category **Integration**) → install → restart HA.
   - Manual: copy `custom_components/emhass_hoymiles_bridge/` into
     `<config>/custom_components/` and restart HA.

2. **YAML packages** (write scripts and balancing)
   The integration copies them into `<config>/packages` at startup. Required
   entry in `configuration.yaml`:

   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```

   (or `!include_dir_merge_named packages`). Without it a Repair appears under
   *Settings → Repairs* with instructions. Restart HA after changing it.

3. **ESPHome firmware**
   - copy `custom_components/emhass_hoymiles_bridge/esphome/hoymiles-inverter.yaml`
     to `<config>/esphome` (the integration does this at startup if the file
     does not exist yet),
   - build and upload the firmware in ESPHome Device Builder (USB the first
     time, then OTA),
   - add the device to HA through the ESPHome integration.

   The file downloads the register packages from GitHub at the release tag
   (`v2026.12.13`), so internet access is needed while compiling. Keep secrets
   (`wifi_ssid`, `wifi_pass`, `fallback_password`, `api_key`) in `secrets.yaml`
   outside the repository.

4. **Integration configuration**
   *Settings → Devices & services → EMHASS Hoymiles Bridge → Configure*:
   - **Contract**: EMHASS plan entities (`p_batt_forecast`, `soc_batt_forecast`,
     `p_grid_forecast`, `p_load_forecast`, `optim_status`) and the current SOC,
   - **Hardware**: the inverter ESPHome device,
   - **Prices and EMHASS**: EMHASS URL + token, PEP sensors, buy/sell price
     mode, horizon, price-tail source, PV forecast,
   - **EV** (optional): charger entity (`switch`/`select`), current entity,
     power sensor, phases, voltage, min/max A.

5. **Dashboard**
   *Settings → Dashboards → Add dashboard* → choose the
   **“EMHASS ↔ Hoymiles”** strategy. The integration registers the JS resource
   itself.

6. **First week — read-only**
   `switch.emhass_hm_bridge_armed` is OFF by default and forced OFF on every
   HA start. After verification you can arm it (or enable `auto_arm`).

## Configuration

The **Configuration** dashboard screen groups the settings exposed as
entities: arming, SOC floor, power deadband, write cadence and budget, price
guard, PV/LEAR forecasts, balancing and EV.

Services: `run_optimization`, `publish_data`, `install_assets` (YAML package
installer).

## Safety

- Dashboard cards **have no write surface** — the EMS mode shows the verified
  readback, and changes go through confirmed setters.
- Every write passes the gates: arming, ownership, plan freshness, deadbands,
  430x preflight, cadence and the daily EEPROM budget.
- The bridge does not replace electrical or grid safety protection.

### ESPHome firmware safety layer (`ems_guard`)

The firmware has its own EMS write gate (`hoymiles/ems_guard.yaml` +
`ems_guard.h`), independent of the Home Assistant gates:

- **H** — if the requested value equals the physical readback, nothing is sent
  (zero EEPROM wear),
- **rate limits** — per-register sliding windows (burst / hourly / daily) plus
  a cooldown; tighter for RCEm registers (259, 306), looser for the rest.
  Defaults: A = 4/8/24, B = 6/12/24, windows 120 s / 1 h / 24 h, 10 min cooldown,
- **observer (write lock)** — blocks dispatch while windows still count
  (wear simulation). It is ON at first start; RESTORE remembers the user's
  choice afterwards,
- dispatched / skipped / rate-limited / observer-blocked counters and the last
  reason are exposed as diagnostic entities; logging is anti-flood,
- thresholds are `substitutions`, changeable over OTA without editing logic.

The ESP32 gate protects inverter memory; it is not an electrical protection,
and neither the firmware nor the bridge manages grid safety.

## Documentation

File and document index: [`docs/FILES.md`](docs/FILES.md).

Key docs: [architecture](docs/ARCHITECTURE.md),
[data flow](docs/BRIDGE_ARCHITECTURE.md),
[configuration options](docs/CONFIG_OPTIONS.md),
[EEPROM budget](docs/BUDŻET_DOBOWY.md),
[balancing migration](docs/balancing-migration.md).

## License and origin

MIT. Dashboard cards and layout come from
[hoymiles-hit-g3-ems](https://github.com/Kaluzaburza/hoymiles-hit-g3-ems)
(MIT, © 2026 Kaluzaburza) and were adapted to the EMHASS bridge world.
Details: `LICENSE`, `THIRD_PARTY_NOTICES.md`.
