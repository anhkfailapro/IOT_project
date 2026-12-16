# Smart Microclimate Monitoring and Anomaly Detection for Network Racks

![Hardware](https://img.shields.io/badge/Hardware-ESP32--S3%20YoloUNO-007EC6?style=flat-square&logo=espressif&logoColor=white)
![Dual-AI](https://img.shields.io/badge/Dual--AI-TinyML%20%2B%20Isolation%20Forest-FE7D37?style=flat-square&logo=tensorflow&logoColor=white)
![Protocol](https://img.shields.io/badge/Protocol-UART%20%7C%20MQTT%20QoS%201%20%7C%20REST-4C1?style=flat-square)
![Platform](https://img.shields.io/badge/Platform-CoreIOT-1E88E5?style=flat-square)
![Offline Buffer](https://img.shields.io/badge/Offline%20Buffer-SQLite%20WAL-9F9F9F?style=flat-square&logo=sqlite&logoColor=white)
![Grade](https://img.shields.io/badge/Grade-10.0%2F10.0%20Target-4C1?style=flat-square)

An IoT system that monitors temperature, humidity and dew point inside a network rack. It detects abnormal conditions and controls a cooling fan. The system has three parts: an ESP32-S3 (YoloUNO) sensor node, a local IoT gateway on a PC, and the CoreIOT platform.

## Table of Contents

1. [Features](#1-features)
2. [System Architecture](#2-system-architecture)
3. [Repository Structure](#3-repository-structure)
4. [Hardware](#4-hardware)
5. [Software Requirements](#5-software-requirements)
6. [Installation](#6-installation)
7. [Flash the Firmware](#7-flash-the-firmware)
8. [Run the Gateway](#8-run-the-gateway)
9. [Demo Scenario](#9-demo-scenario)
10. [Retrain the TinyML Model](#10-retrain-the-tinyml-model)
11. [Tests](#11-tests)
12. [Known Limitations](#12-known-limitations)
13. [Authors and Supervisor](#13-authors-and-supervisor)

## 1. Features

| ID | Feature | Runs on |
|---|---|---|
| F01 | Reads temperature and humidity (DHT20) every 2 s; computes dew point and dew-point spread | ESP32-S3 node |
| F02 | Predicts condensation / overheat risk with a TinyML model on the ESP32-S3 | ESP32-S3 node |
| F03 | Automatic PWM fan control (0 / 50 / 100 %); manual override for 60 s | ESP32-S3 node |
| F04 | Shows temperature, humidity, fan speed, mode and risk on a 16x2 LCD | ESP32-S3 node |
| F05 | Receives telemetry over USB UART, buffers it in SQLite (WAL) and syncs to CoreIOT when online | PC gateway |
| F06 | Anomaly detection with Isolation Forest | PC gateway |
| F07 | Local SCADA web UI at `http://localhost:5050` | PC gateway |
| F08 | CoreIOT dashboard: telemetry, charts, fan and threshold control over RPC | CoreIOT |
| F09 | Sync with a Gateway device on CoreIOT through the Gateway API | PC gateway ↔ CoreIOT |

## 2. System Architecture

<!-- TODO: add the architecture diagram here, for example:
![System architecture](docs/diagrams/architecture_en.png)
-->

> _Architecture diagram: to be added._

Data flow:

```
DHT20 --I2C--> ESP32-S3 (TinyML, PWM fan, LCD) --USB UART JSON--> PC Gateway
PC Gateway (Isolation Forest, SQLite WAL, SCADA :5050) --MQTT QoS 1--> CoreIOT (dashboard, rule chain alarms)
CoreIOT RPC / SCADA buttons --> PC Gateway --UART JSON--> ESP32-S3 (fan)
CoreIOT OTA package --> PC Gateway (download + checksum) --WiFi ArduinoOTA--> ESP32-S3
```

## 3. Repository Structure

```
IOT_Project/
├── firmware/                         # ESP32-S3 node (PlatformIO)
│   ├── platformio.ini                # envs yolo_uno_v101 / yolo_uno_v102 (OTA demo)
│   ├── include/                      # config.h, secrets.example.h, module headers, TinyML model
│   ├── src/
│   │   ├── main.cpp                  # setup() + loop()
│   │   ├── sensors.cpp               # DHT20, dew point, TinyML risk
│   │   ├── fan_control.cpp           # PWM fan, auto hysteresis, 60 s manual override
│   │   ├── lcd_display.cpp           # 16x2 LCD
│   │   ├── telemetry.cpp             # JSON line on Serial every 2 s
│   │   ├── commands.cpp              # commands from the gateway
│   │   ├── wifi_ota.cpp              # WiFi + ArduinoOTA
│   │   └── app_state.cpp             # shared state
│   ├── tinyml/train_tinyml.py        # data generation, training, model export
│   └── releases/                     # firmware_v1.0.1.bin, firmware_v1.0.2.bin
├── gateway/                          # local IoT gateway (Python package, run: python -m gateway)
│   ├── main.py  config.py  .env.example
│   ├── core/                         # LocalHardwareGateway + per-line telemetry pipeline
│   ├── transport/                    # USB UART adapter + telemetry parser
│   ├── cloud/                        # CoreIOT MQTT callbacks, RPC handler, OTA manager
│   ├── storage/offline_buffer.py     # SQLite WAL store-and-forward buffer
│   ├── ai/isolation_detector.py      # Isolation Forest anomaly detector
│   ├── alarm/hazard_log.py           # alarm state + hazard event log
│   └── web/                          # SCADA server (port 5050) + static/index.html
├── coreiot/
│   ├── rule_chains/rack_microclimate_rule_chain.json   # alarms: overheat/humidity, condensation, AI anomaly
│   └── scripts/upload_ota_firmware.py                  # upload + assign an OTA package on CoreIOT
├── tests/                            # automated tests
├── docs/                             # diagrams and report
├── run_system.py                     # one-command launcher
├── requirements.txt
└── README.md
```

The `backup/` folders hold old or unfinished code. That code is not part of the running system.

## 4. Hardware

| Device | Connection |
|---|---|
| YoloUNO (ESP32-S3) | USB-C to the PC |
| DHT20 | I2C port (red), address 0x38, SDA = GPIO11, SCL = GPIO12 |
| 16x2 LCD with I2C module | I2C port (red), address 0x21 |
| DC fan + driver board | PWM on GPIO6 (D3), 25 kHz, 8-bit |
| PC (Windows / Linux) | Runs the gateway; needs Internet; same WiFi network as the node for OTA |

## 5. Software Requirements

- VS Code + PlatformIO (or PlatformIO Core `pio`)
- Python 3.10 or newer, Git
- A CoreIOT account (https://app.coreiot.io) and the access token of one device

## 6. Installation

```bash
git clone <REPO_URL>
cd IOT_Project
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
```

On CoreIOT, create a device. To use the Gateway API mode, turn on **Is gateway**. Copy the device access token.

Local settings (both files are git-ignored):

| File | Copy from | Content |
|---|---|---|
| `gateway/.env` | `gateway/.env.example` | `COREIOT_TOKEN=<your device token>` |
| `firmware/include/secrets.h` | `firmware/include/secrets.example.h` | `WIFI_SSID`, `WIFI_PASS` (needed for OTA) |

> **Security:** never write tokens or WiFi passwords in tracked files. `--token` on the command line overrides `gateway/.env`.

## 7. Flash the Firmware

```bash
pio run -d firmware -e yolo_uno_v101 -t upload
pio device monitor -b 115200
```

Expected result: the Serial Monitor prints one JSON line every 2 seconds, for example:

```json
{"fw_version":"1.0.1","wifi_connected":true,"wifi_status":"CONNECTED (192.168.1.50)","ip":"192.168.1.50","temp":28.40,"humi":65.20,"dew_point":21.24,"dew_spread":7.16,"fan_speed":0,"fan_mode":"AUTO","tinyml_risk":0.000,"risk_label":"LOW","alert":false}
```

To test the fan, type a command in the Serial Monitor: `{"fan_speed":50}` (manual mode for 60 s) or `auto` (back to automatic mode).

**Close the Serial Monitor before you start the gateway.** Two programs cannot use the same COM port.

## 8. Run the Gateway

Run from the repository root:

```bash
python -m gateway --port <COM_PORT> --gateway-api
# or the launcher (auto-detects the port and opens http://localhost:5050):
python run_system.py
```

| Option | Meaning | Default |
|---|---|---|
| `--port` | COM port of the ESP32-S3 (for example `COM3`, `/dev/ttyACM0`) | auto-detect |
| `--baud` | UART baud rate | 115200 |
| `--token` | Device access token on CoreIOT | `COREIOT_TOKEN` from `gateway/.env` |
| `--gateway-api` | Send data with the Gateway API (`v1/gateway/telemetry`), child device `YOLOUNO_MICROCLIMATE_01` | off |
| `--device-api` | Send data with the Device API (`v1/devices/me/telemetry`) | – |
| `--esp32-ip` | Node IP for OTA (normally read from telemetry) | – |
| `--ota-delay` | Seconds to wait before an assigned OTA package is flashed | 60 |
| `--web-port` | Port of the SCADA web UI | 5050 |

Expected result:

- The gateway log prints `[UART RX ESP32-S3]` every 2 seconds.
- `http://localhost:5050` shows `COREIOT: CONNECTED`, `BUFFER: 0` and the temperature, humidity and dew point values.
- The CoreIOT dashboard shows new values.

Runtime files are written to `gateway/data/` (SQLite buffer, downloaded OTA image) and `gateway/logs/` (hazard log). Both are git-ignored.

### OTA update (v1.0.1 → v1.0.2)

1. The node runs v1.0.1 and is on WiFi (its IP appears in the telemetry).
2. Upload and assign v1.0.2 on CoreIOT:
   `python coreiot/scripts/upload_ota_firmware.py --file firmware/releases/firmware_v1.0.2.bin`
   (the CoreIOT login is read from environment variables; see `--help`).
3. The gateway receives the package, downloads it, checks the checksum and flashes the node with ArduinoOTA. Press **Load / Run OTA** on the SCADA page to start at once.
4. After reboot, the telemetry shows `"fw_version":"1.0.2"` on the SCADA page and on CoreIOT.

## 9. Demo Scenario

| Step | Action | Expected result |
|---|---|---|
| 1 | Retrain the TinyML model (section 10), flash the firmware, check the JSON lines in the Serial Monitor | One JSON line every 2 s |
| 2 | Close the Serial Monitor (cable stays plugged in), start the gateway, open `http://localhost:5050` | Live values on the SCADA page and on CoreIOT |
| 3 | Set the fan from the SCADA page and from the CoreIOT dashboard (`setFanSpeed`) | Fan speed changes; LCD shows `MAN` |
| 4 | Hold the DHT20 with a wet hand | Humidity rises above the threshold; warning on SCADA and CoreIOT; fan runs automatically |
| 5 | Release the sensor and place it near the fan | Humidity drops; alarm clears; fan stops |
| 6 | Press **Load / Run OTA** | v1.0.2 is flashed; SCADA and CoreIOT show the new version and keep working |

Supported RPC methods: `setFanSpeed`, `setTempThreshold`, `setHumidityThreshold` and the matching `get` methods.

## 10. Retrain the TinyML Model

No hardware is needed for this step.

```bash
python firmware/tinyml/train_tinyml.py
```

The script generates 2500 synthetic samples (seed 42) and trains a logistic regression model. It prints the test accuracy (about 95 %) and rewrites `firmware/include/tinyml_microclimate_model.h`. Flash the firmware again after retraining.

## 11. Tests

```bash
python -m pytest tests -q --ignore=tests/backup
```

Note: some tests in `tests/` still check data fields from an earlier version and can fail. These tests are being updated.

## 12. Known Limitations

- The TinyML training data is synthetic. It is not long-term measured data.
- MQTT to CoreIOT uses port 1883 without TLS encryption.
- ArduinoOTA on the node has no password: any device on the same WiFi can flash it.
- The system has one sensor node, connected to the gateway over USB.

## 13. Authors and Supervisor

**Supervisor**
* **University:** Ho Chi Minh City University of Technology — VNU-HCM (HCMUT) — Faculty of Computer Science and Engineering
* **Course:** IoT Application Development (`CO3054`) — Semester 261
* **Instructor:** Dr. Le Trong Nhan

**Team members**

| No. | Name | Student ID | Email 
|---|---|---|---|
| 1 | Do Khanh Trinh | 2313635 | dokat0903000@gmail.com / trinh.do2005@hcmut.edu.vn|
| 2 | Chu Quang Truong | 2313698 | chuquangtruong06102005@gmail.com / truong.chuquang61005@hcmut.edu.vn |
