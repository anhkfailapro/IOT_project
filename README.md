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
![System architecture](04_Docs_Media/diagrams/architecture_en.png)
-->

> _Architecture diagram: to be added._

Data flow:

```
DHT20 --I2C--> ESP32-S3 (TinyML, PWM fan, LCD) --USB UART JSON--> PC Gateway
PC Gateway (Isolation Forest, SQLite WAL, SCADA :5050) --MQTT QoS 1--> CoreIOT (dashboard)
CoreIOT RPC --> PC Gateway --UART JSON--> ESP32-S3 (fan)
```

## 3. Repository Structure

```
IOT_Project/
├── 01_Firmware_EndNode/        # ESP32-S3 node firmware (PlatformIO)
│   ├── src/main.cpp            # DHT20, dew point, TinyML, PWM fan, LCD, JSON over UART
│   ├── include/tinyml_microclimate_model.h   # Exported TinyML model
│   ├── tinyml/train_tinyml.py  # Data generation, training, model export
│   └── platformio.ini
├── 02_Local_Gateway/
│   ├── hardware_gateway/LocalGateway.py      # Gateway: UART, SQLite, MQTT to CoreIOT, RPC
│   └── ui/                     # isolation_detector.py, gateway_infrastructure.py (SCADA :5050)
├── 03_CoreIOT_Config/          # CoreIOT configuration
├── 04_Docs_Media/              # Images and diagrams
├── 05_Guideline/               # Report template and report
├── 06_Test/                    # Automated tests
├── requirements.txt
└── README.md
```

The `backup/` folders hold code for features that are not finished. That code is not part of the running system.

## 4. Hardware

| Device | Connection |
|---|---|
| YoloUNO (ESP32-S3) | USB-C to the PC |
| DHT20 | I2C port (red), address 0x38, SDA = GPIO11, SCL = GPIO12 |
| 16x2 LCD with I2C module | I2C port (red), address 0x21 |
| DC fan + driver board | PWM on GPIO6 (D3), 25 kHz, 8-bit |
| PC (Windows / Linux) | Runs the gateway; needs Internet |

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

> **Security:** do not write access tokens or WiFi passwords in the source code, and do not commit them. Pass the token with `--token` at run time.

## 7. Flash the Firmware

```bash
pio run -d 01_Firmware_EndNode -t upload
pio device monitor -b 115200
```

Expected result: the Serial Monitor prints one JSON line every 2 seconds, for example:

```json
{"temp":28.40,"humi":65.20,"dew_point":21.24,"dew_spread":7.16,"fan_speed":0,"fan_mode":"AUTO","tinyml_risk":0.000,"risk_label":"LOW","alert":false}
```

To test the fan, type a command in the Serial Monitor: `{"fan_speed":50}` (manual mode for 60 s) or `auto` (back to automatic mode).

**Close the Serial Monitor before you start the gateway.** Two programs cannot use the same COM port.

## 8. Run the Gateway

```bash
python 02_Local_Gateway/hardware_gateway/LocalGateway.py --port <COM_PORT> --token <COREIOT_TOKEN> --gateway-api
```

| Option | Meaning | Default |
|---|---|---|
| `--port` | COM port of the ESP32-S3 (for example `COM3`, `/dev/ttyACM0`) | COM3 |
| `--baud` | UART baud rate | 115200 |
| `--token` | Device access token on CoreIOT | – |
| `--gateway-api` | Send data with the Gateway API (`v1/gateway/telemetry`), child device `YOLOUNO_MICROCLIMATE_01` | off |
| `--device-api` | Send data with the Device API (`v1/devices/me/telemetry`) | – |
| `--web-port` | Port of the SCADA web UI | 5050 |

Expected result:

- The gateway log prints `[UART RX ESP32-S3]` every 2 seconds.
- `http://localhost:5050` shows `COREIOT: CONNECTED`, `BUFFER: 0` and the temperature, humidity and dew point values.
- The CoreIOT dashboard shows new values.

## 9. Demo Scenario

| Step | Action | Expected result |
|---|---|---|
| 1 | Leave the node at room conditions | Fan 0 %, `risk_label` = LOW, SCADA shows NORMAL |
| 2 | Blow warm or humid air on the DHT20 | `tinyml_risk` rises; fan goes to 50 % then 100 %; `alert` = true; `is_anomaly` = 1 |
| 3 | Press 0 % / 50 % / 100 % on the SCADA UI | Fan speed changes; LCD shows `MAN` |
| 4 | Send the `setFanSpeed` RPC from the CoreIOT dashboard | Fan speed changes |
| 5 | Disconnect the PC from the Internet for about 1 minute, then reconnect | `BUFFER` grows while offline and returns to 0 after reconnect; CoreIOT data has no gap |

Supported RPC methods: `setFanSpeed`, `setTempThreshold`, `setHumidityThreshold` and the matching `get` methods.

## 10. Retrain the TinyML Model

No hardware is needed for this step.

```bash
python 01_Firmware_EndNode/tinyml/train_tinyml.py
```

The script generates 2500 synthetic samples (seed 42) and trains a logistic regression model. It prints the test accuracy (about 95 %) and rewrites `01_Firmware_EndNode/include/tinyml_microclimate_model.h`. Flash the firmware again after retraining.

## 11. Tests

```bash
python -m pytest 06_Test -q
```

Note: some tests in `06_Test` still check data fields from an earlier version and can fail. These tests are being updated.

## 12. Known Limitations

- The TinyML training data is synthetic. It is not long-term measured data.
- MQTT to CoreIOT uses port 1883 without TLS encryption.
- The system has one sensor node, connected to the gateway over USB.

## 13. Authors and Supervisor

**Supervisor**
* **University:** Ho Chi Minh City University of Technology — VNU-HCM (HCMUT) — Faculty of Computer Science and Engineering
* **Course:** IoT Application Development (`CO3054`) — Semester 261
* **Instructor:** Dr. Le Trong Nhan

**Team members**

| No. | Name | Student ID | Email 
|---|---|---|---|
| 1 | Do Khanh Trinh | 2313635 | dokat0903000@gamil.com |
| 2 | Chu Quang Truong | 2313698 | chuquangtruong06102005@gmail.com / truong.chuquang61005@hcmut.edu.vn |
