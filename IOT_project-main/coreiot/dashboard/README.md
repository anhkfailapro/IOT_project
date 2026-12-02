# CoreIOT Setup and Dashboard

This folder describes the CoreIOT (ThingsBoard-based) configuration of the rack microclimate system. It also holds the exported dashboard.

## 1. Platform

| Item | Value |
|---|---|
| Web UI | https://app.coreiot.io |
| MQTT host / port | `app.coreiot.io` / `1883` |

Access tokens are stored only on the local machine. Never commit a token to this repository.

## 2. Devices

| Device | Role |
|---|---|
| `rack-gateway` | Gateway device (option "Is gateway" enabled). The Raspberry Pi gateway connects with its token. |
| `rack01-main` | ESP32-S3 #1 (main node). Created automatically by the gateway. |
| `rack01-act` | ESP32-S3 #2 (actuator node). Created automatically by the gateway. |
| `rack01-main-sim` | Test device. Receives simulated telemetry during development. |

## 3. Thresholds (shared attributes)

Set once on device `rack01-main` → Attributes → Shared attributes.

| Attribute | Unit | Initial value |
|---|---|---|
| `temp_high` | °C | 35 |
| `hum_high` | %RH | 75 |

The values stored on CoreIOT are the values the system uses. They can be changed on the dashboard without a firmware update. This table only records the initial values.

## 4. Dashboard

Dashboard name: `Rack01 microclimate`.

Widgets:

- Time-series chart: `temperature` and `humidity` of `rack01-main`.
- Value cards: latest `temperature`, `humidity`, `relay_state`.
- Switch: relay of `rack01-act` (RPC method `setRelay`).
- Shared-attribute editor: `temp_high`, `hum_high`.
- Alarm table: active threshold alarms.

### Export

1. Open the dashboard → Export dashboard.
2. Save the file in this folder as `rack01_dashboard.json`.
3. Open the file and check that it contains no access token before you commit it.

### Screenshots

Put dashboard screenshots in `screenshots/` in this folder. Show real-time temperature and humidity, relay state, and alarm state. These screenshots are evidence for the report.

## 5. Related files

- RuleChains: `../rulechains/`
