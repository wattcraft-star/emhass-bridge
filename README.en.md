# EMHASS ↔ Hoymiles bridge

> English translation of [`README.md`](README.md). The Polish README is the
> canonical version for now.

Home Assistant integration connecting **EMHASS** with a **Hoymiles HIT**
inverter (HIT-10L-G3 family) and optional battery balancing. EMHASS remains the
only planner: the bridge translates its plan into verified inverter writes, enforces
write ownership and never lets two mechanisms write at the same time.

## What you get

**Inverter control with hardware confirmation**
- mode, charge/discharge power and SOC threshold writes through the bridge
  setters, with 430x readback and ACK confirmation,
- gates: arming, control ownership, plan freshness, deadbands, register
  preflight, 300 s cadence and a daily EEPROM budget,
- double inverter-memory protection: HA gates + `ems_guard` firmware,
- guards: SOC floor, price guard, off-grid/grid loss, owner conflict and
  near-slot-end write blocking.
- **ImportGuard**: grid-connection protection (W threshold) — after a sustained
  breach it blocks the plan (`k:import_guard` gate) and forces self-use once;
  it recovers on PV surplus, low import or maximum time. Configured in the
  *ImportGuard* section; entities: switch and binary sensor.

**Planning with EMHASS**
- the bridge builds price, PV and load inputs and sends them to EMHASS,
- MPC every 15/30 min at the slot boundary (:00:05 / :30:05), clock-driven
  instead of YAML,
- plan restore after restart, watchdog and a plan-profit cache,
- planned EEPROM writes, battery energy and cycle sensors.

**Prices and price guard**
- PEP layer: buy, sell and forecast prices across the selected horizon,
- price-tail filling (RDN, LEAR, day profile, hold_last) with fallback,
- minimum sell / maximum buy guard, independent of the sell mode.

**Storage and EV**
- battery balancing (b2 cycle) as an optional YAML package,
- balancing shadow: Python compares its decisions with YAML without writing
  to the inverter,
- EV charger control: on/off or 6–16 A current from the plan (W→A),
  `switch`/`select`,
- charger power measurement separate from the setter entity,
- household load without selected loads sensor (EMHASS input).

**Dashboard and diagnostics**
- Aurora dashboard (18 views) as a **Lovelace strategy**; the JS registers
  itself,
- cards with sample inspection, horizon selection and a width limit,
- diagnostic sensors: status, write-block reasons, control owner, physical
  response, decisions, load, prices, plan profit and shadow.

**Install and maintenance**
- HACS plus an automatic installer for the YAML packages and the ESPHome YAML,
- options through config flow; some settings as runtime entities,
- services: `run_optimization`, `publish_data`, `install_assets`,
- offline tests (no HA) and documentation in `docs/`.

## Requirements

**To run the bridge:**
- Home Assistant 2026.10+ with Recorder,
- a Hoymiles inverter ESPHome node running the `ems_guard` firmware
  (`custom_components/emhass_hoymiles_bridge/esphome/hoymiles-inverter.yaml`),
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
     to `<config>/esphome` and `…/esphome/ems_guard.h` to
     `<config>/esphome/hoymiles/` (the integration does this at startup if the
     files do not exist yet; without the integration, copy the header manually),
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

Main config-flow choices (*Prices and EMHASS* section):
- optimization action: `dayahead-optim` / `naive-mpc-optim`,
- horizon 27 / 51 / 75 h and step 15 / 30 min,
- buy/sell price mode and price-tail source,
- price guard (min sell / max buy),
- dynamic SOC floor (temperature, alerts, PV forecast).

The EMHASS cost function (`keep/auto/cost/profit/self-consumption`) is a
separate entity, `select.emhass_hm_bridge_cost_function` (runtime setting),
not a config-flow option. Full list: [`docs/CONFIG_OPTIONS.md`](docs/CONFIG_OPTIONS.md).

Services: `run_optimization`, `publish_data`, `install_assets` (YAML package
installer).

## EMHASS configuration

The bridge does not plan on its own: EMHASS needs correct inputs and an API
token.

### Connection

- On the bridge set the **EMHASS URL** (`emhass_url`) and **API token**
  (`emhass_api_token`).
- In EMHASS set `hass_url` (Home Assistant address as seen from the add-on) and
  `long_lived_token` (HA token used to publish plan entities).
- The bridge sends runtime parameters to EMHASS (`load_cost_forecast`,
  `prod_price_forecast`, `pv_power_forecast`, `prediction_horizon`, `soc_init`,
  `soc_final`, SOC thresholds, `def_load_config`) and reads `/api/v1/plan` and
  `GET /get-config`.

### EMHASS entities to connect

| EMHASS setting | HA entity |
|---|---|
| `sensor_power_photovoltaics` | `sensor.hoymiles_inverter_pv_total_power_direct` |
| `sensor_power_load_no_var_loads` | `sensor.emhass_hm_bridge_power_load_no_var_loads` |
| `sensor_battery_state_of_charge` | `sensor.hoymiles_inverter_battery_soc_bms` |
| `sensor_power_battery` | `sensor.hoymiles_inverter_battery_power_bms` |
| `sensor_power_photovoltaics_forecast` | `sensor.solcast_pv_forecast_aktualna_moc` |
| `hass_url` | HA address, e.g. `http://192.168.1.184:8123` |
| `long_lived_token` | HA token (publishing plan entities) |

`load_cost_forecast` and `prod_price_forecast` are sent by the bridge from the
PEP layer, so EMHASS's own tariff is only a fallback.
`sensor_power_load_no_var_loads` should be the household load **without** the
EV charger and other separately modeled loads (configured on the
Configuration screen).

### EMHASS parameters

- `optimization_time_step`: 15 or 30 min (the bridge derives
  `prediction_horizon` from its horizon),
- `number_of_deferrable_loads` + `nominal_power_of_deferrable_loads`,
  `minimum_power_of_deferrable_loads`, `operating_hours_of_each_deferrable_load`,
  `treat_deferrable_load_as_semi_cont` for the EV charger,
- battery: `battery_nominal_energy_capacity`, `battery_charge_power_max`,
  `battery_discharge_power_max`, `maximum_power_from_grid`,
- `load_forecast_method: naive`, `set_use_battery: true`, `set_use_pv: true`.

### What the bridge reads from EMHASS

| EMHASS entity | Role in the bridge |
|---|---|
| `sensor.p_batt_forecast` | battery power plan (Contract) |
| `sensor.soc_batt_forecast` | SOC plan (Contract) |
| `sensor.p_grid_forecast` | grid plan (Contract) |
| `sensor.p_load_forecast` | load forecast (Contract) |
| `sensor.optim_status` | optimization status (Contract) |
| `sensor.p_deferrable0` | EV plan (optional, EV section) |

## Safety

- Dashboard cards **have no write surface** — the inverter mode shows the verified
  readback, and changes go through confirmed setters.
- Every write passes the gates: arming, ownership, plan freshness, deadbands,
  430x preflight, cadence and the daily EEPROM budget.
- The bridge does not replace electrical or grid safety protection.

### ESPHome firmware safety layer (`ems_guard`)

The firmware has its own inverter write gate (`hoymiles/ems_guard.yaml` +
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

## ha-smart-storage-ems

Portions of this repository are taken from the project
[jannowakk/ha-smart-storage-ems](https://github.com/jannowakk/ha-smart-storage-ems),
licensed under AGPL-3.0. The included code covers:

- EMS contract patterns (`contracts.py`),
- cost function (`costfun.py`),
- SOC floor logic (`soc_floor_logic.py`),
- balancing entity selection (`emhass_hm_bridge_balancing.yaml`),
- EMS/GCF setter scripts (`emhass_hm_bridge_setters.yaml`).

The original AGPL-3.0 license text is available in the `LICENSE` file
(portion `ha-smart-storage-ems`).
