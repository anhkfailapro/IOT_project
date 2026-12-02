# Microclimate Monitoring and Anomaly Detection for Network Rack Cabinets

A multi-node IoT system that watches the temperature and humidity inside a network rack cabinet. It raises an alarm when a value passes a threshold, and it switches a cooling fan on and off. It uses two ESP32-S3 boards (YoloUNO), a Raspberry Pi as a local IoT gateway, and the CoreIOT cloud platform.

---

## 1. What the system does

| Feature | Where it runs |
|---|---|
| Reads temperature and humidity from a DHT20 sensor (I²C) and shows them on a 16×2 LCD | ESP32-S3 #1 (`rack01-main`) |
| Local web page with login: live values and a relay on/off control | ESP32-S3 #1 |
| Sends relay commands over ESP-NOW (radio, no router needed) to the actuator node | ESP32-S3 #1 → #2 |
| Switches a relay that powers a DC fan, and confirms every command | ESP32-S3 #2 (`rack01-act`) |
| Local MQTT broker with user/password and per-device access rules | Raspberry Pi (Mosquitto) |
| Gateway: forwards telemetry to CoreIOT and forwards CoreIOT commands to the devices | Raspberry Pi (Python) |
| Dashboard, threshold alarm, rule chain, remote relay control | CoreIOT |
| Over-the-air (OTA) firmware update with SHA-256 check | ESP32-S3 #1 ↔ CoreIOT |

## 2. Architecture

Diagrams (open with [draw.io](https://app.diagrams.net) → File → Open):

- `docs/diagrams/architecture.drawio`: system architecture
- `docs/diagrams/hardware.drawio`: wiring of both boards

```
              CoreIOT (cloud): dashboard · rule chain · alarm · OTA server
                 ▲  MQTT gateway API                      ▲  OTA only
                 │                                        │
        Raspberry Pi: Mosquitto + Python gateway          │
                 ▲  MQTT  rack/<device>/...               │
                 │                                        │
   DHT20 + LCD ──I²C── ESP32-S3 #1 (rack01-main) ─────────┘ ◄── browser (HTTP)
                              │ ESP-NOW
                       ESP32-S3 #2 (rack01-act) ──GPIO── relay ── DC fan
```

All data and commands go through the Pi gateway. ESP32-S3 #1 connects directly to CoreIOT only for OTA.

## 3. Repository layout

```
.
├── YoloUNO_PlatformIO-ESP32_1/   firmware for ESP32-S3 #1 (main node), PlatformIO project
│   ├── include/secrets.example.h   template for your local secrets.h
│   └── lib/ota/                    OTA module
├── YoloUNO_PlatformIO-ESP32_2/   firmware for ESP32-S3 #2 (actuator node), PlatformIO project
├── gateway/                      Raspberry Pi gateway (Python)
│   ├── rack_gateway/               source code
│   ├── tests/                      unit tests (pytest)
│   ├── mosquitto/                  broker config + access rules
│   └── systemd/                    service file
├── coreiot/
│   ├── dashboard/README.md         CoreIOT devices, thresholds, dashboard
│   └── rulechains/                 exported rule chains (JSON)
└── docs/diagrams/                architecture and hardware diagrams
```

## 4. Hardware

| Qty | Part | Notes |
|---|---|---|
| 2 | YoloUNO (ESP32-S3) + USB-C data cable | Board #1 and board #2 |
| 1 | DHT20 temperature/humidity sensor | I²C, address 0x38 |
| 1 | 16×2 LCD with I²C backpack | Address found automatically (0x27, 0x3F or 0x21) |
| 1 | Relay module + small DC fan + DC supply | Do **not** switch mains power |
| 1 | Raspberry Pi (Raspberry Pi OS) | Same 2.4 GHz network as board #1 |
| 1 | 2.4 GHz WiFi router with Internet | Set a **fixed** WiFi channel (see §6.3) |

Wiring:

| From | To | Note |
|---|---|---|
| DHT20 | Board #1, any RED (I²C) port | SDA = GPIO 11, SCL = GPIO 12 |
| LCD | Board #1, another RED (I²C) port | Same I²C bus |
| Relay IN | Board #2, GPIO set by `ACTUATOR_PIN` | See §6.3 |
| Relay COM / NO | Fan supply (+) / fan (+) | Fan (−) to supply (−) |

## 5. Software you need

- VS Code + PlatformIO extension, or the PlatformIO CLI (`pio`)
- Git
- On the Pi: Python 3.9 or newer, `mosquitto`, `mosquitto-clients`
- A CoreIOT account (https://app.coreiot.io)

## 6. Setup and run

Do the steps in this order. Never commit real passwords or tokens. `secrets.h` and `.env` are git-ignored.

### 6.1 CoreIOT

1. Devices → Add device → name `rack-gateway` → tick **Is gateway** → save. Copy its access token. This is `<COREIOT_GATEWAY_TOKEN>`.
2. Rule chains → Import → `coreiot/rulechains/rack_anomaly_rulechain.json`.
3. Devices, thresholds and dashboard: follow `coreiot/dashboard/README.md`.

Devices `rack01-main` and `rack01-act` appear automatically under the gateway after the first data arrives (§6.2).

### 6.2 Raspberry Pi: broker and gateway

The service file expects the repository at `/home/pi/iot`.

```bash
git clone <REPO_URL> /home/pi/iot
cd /home/pi/iot

# Mosquitto with login and access rules
sudo apt install -y mosquitto mosquitto-clients
sudo cp gateway/mosquitto/rack.conf /etc/mosquitto/conf.d/rack.conf
sudo cp gateway/mosquitto/rack.acl  /etc/mosquitto/rack.acl
sudo mosquitto_passwd -c /etc/mosquitto/passwd gateway       # asks for <LOCAL_MQTT_PASSWORD>
sudo mosquitto_passwd    /etc/mosquitto/passwd rack01-main   # asks for <RACK01_MAIN_PASSWORD>
sudo chown mosquitto: /etc/mosquitto/passwd /etc/mosquitto/rack.acl
sudo chmod 600 /etc/mosquitto/passwd
sudo systemctl restart mosquitto

# Gateway
cd gateway
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
nano .env                      # see the table below
.venv/bin/python -m rack_gateway
```

`gateway/.env`:

| Variable | Example |
|---|---|
| `LOCAL_MQTT_HOST` | `127.0.0.1` |
| `LOCAL_MQTT_PORT` | `1883` |
| `LOCAL_MQTT_TLS` | `0` |
| `LOCAL_MQTT_USERNAME` | `gateway` |
| `LOCAL_MQTT_PASSWORD` | `<LOCAL_MQTT_PASSWORD>` |
| `COREIOT_HOST` | `app.coreiot.io` |
| `COREIOT_PORT` | `1883` |
| `COREIOT_TLS` | `0` |
| `COREIOT_GATEWAY_TOKEN` | `<COREIOT_GATEWAY_TOKEN>` |
| `GATEWAY_DEVICES` | `rack01-main,rack01-act` |
| `LOG_LEVEL` | `INFO` |

Run the gateway as a service (optional):

```bash
sudo cp systemd/rack-gateway.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now rack-gateway
journalctl -u rack-gateway -f
```

### 6.3 ESP32-S3 #2 (actuator node): flash first

Edit `YoloUNO_PlatformIO-ESP32_2/platformio.ini` → `build_flags`:

```ini
    -D USE_MOCK_HARDWARE=0         ; 1 = no real relay output
    -D ACTUATOR_PIN=<GPIO>         ; pin wired to relay IN
    -D ACTUATOR_ACTIVE_HIGH=1      ; 0 if your relay switches on LOW
    -D DEFAULT_ESPNOW_CHANNEL=<CH> ; must equal your router's WiFi channel
```

Build and flash (plug in only this board):

```bash
pio device list
pio run -d YoloUNO_PlatformIO-ESP32_2 -t upload --upload-port <COM_PORT>
pio device monitor -p <COM_PORT> -b 115200
```

Write down the MAC address from the log line `[ACT-ESPNOW] Ready on channel ..., STA MAC: ...`.

First upload only: hold **BOOT**, plug in USB, release **BOOT**, then upload. Press **RESET** after the upload.

### 6.4 ESP32-S3 #1 (main node)

1. Copy `YoloUNO_PlatformIO-ESP32_1/include/secrets.example.h` to `secrets.h` in the same folder, and fill in:

   | Define | Value |
   |---|---|
   | `WIFI_SSID`, `WIFI_PASSWORD` | 2.4 GHz router |
   | `MQTT_BROKER_HOST`, `MQTT_BROKER_PORT` | Pi IP address, `1883` |
   | `MQTT_USERNAME`, `MQTT_PASSWORD` | `rack01-main`, `<RACK01_MAIN_PASSWORD>` |
   | `COREIOT_OTA_HOST`, `COREIOT_OTA_TOKEN` | `app.coreiot.io`, token of device `rack01-main` (Manage credentials) |
   | `WEBUI_AUTH_USER`, `WEBUI_AUTH_PASS` | login for the local web page |

2. Add the MAC of board #2 to `build_flags` in `YoloUNO_PlatformIO-ESP32_1/platformio.ini`:

   ```ini
       -D ACT_NODE_MAC="{0x..,0x..,0x..,0x..,0x..,0x..}"
   ```

3. Build and flash:

   ```bash
   pio run -d YoloUNO_PlatformIO-ESP32_1 -t upload --upload-port <COM_PORT>
   pio device monitor -p <COM_PORT> -b 115200
   ```

The serial log shows the WiFi IP, `[MQTT] Connected to gateway broker`, sensor values every 3 s, and `[ota]` lines.

## 7. Interfaces

### 7.1 Local MQTT (board #1 ↔ Pi)

| Topic | Direction | Payload example |
|---|---|---|
| `rack/rack01-main/telemetry` | #1 → Pi | `{"temperature":27.4,"humidity":61.2,"rssi":-58,"fw_version":"1.0.0"}` |
| `rack/rack01-act/telemetry` | #1 → Pi | `{"relay_state":true}` |
| `rack/<device>/status` | #1 → Pi, retained | `{"online":true}`; broker sends `{"online":false}` if #1 drops |
| `rack/<device>/cmd` | Pi → #1 | `{"id":17,"method":"setRelay","params":{"state":true}}` |
| `rack/<device>/cmd/ack` | #1 → Pi | `{"id":17,"ok":true,"error":null}` |

`<device>` is `rack01-main` or `rack01-act`. `setRelay` is accepted for `rack01-act`.

### 7.2 Pi → CoreIOT

The ThingsBoard gateway MQTT API: `v1/gateway/connect`, `v1/gateway/disconnect`, `v1/gateway/telemetry`, `v1/gateway/rpc`.

### 7.3 Web API on board #1 (HTTP Basic Auth)

| Method | Path | Body / reply |
|---|---|---|
| GET | `/` | HTML page |
| GET | `/api/status` | `{"sensor_ok":true,"temperature":27.4,"humidity":61.2,"relay_state":0,"uptime_sec":120}` |
| POST | `/api/relay` | body `{"state":1}` → `{"ok":true,"relay_state":1}` |

### 7.4 ESP-NOW (board #1 ↔ board #2)

8-byte packed struct `espnow_msg_t` (`include/espnow_protocol.h`, same file on both boards): `magic` 0xA6, `version` 1, `msg_type` (1 = command, 2 = acknowledgement), `relay_state`, `seq`, `reserved`. Board #2 answers every command with an acknowledgement that carries the same `seq`.

## 8. Testing

### 8.1 Gateway unit tests (any PC, no hardware)

```bash
cd gateway
python -m venv .venv
.venv/bin/pip install -r requirements-dev.txt     # Windows: .venv\Scripts\pip
.venv/bin/python -m pytest                        # all tests must pass
```

### 8.2 Firmware build check (no hardware)

Create a `secrets.h` with dummy values first (§6.4). Then:

```bash
pio run -d YoloUNO_PlatformIO-ESP32_1
pio run -d YoloUNO_PlatformIO-ESP32_2
```

### 8.3 Gateway test without ESP32 boards

On the Pi, act as board #1 with the Mosquitto command-line tools:

```bash
P='-h localhost -u rack01-main -P <RACK01_MAIN_PASSWORD>'
mosquitto_pub $P -t rack/rack01-main/status -r -m '{"online":true}'
mosquitto_pub $P -t rack/rack01-main/telemetry -m '{"temperature":27.4,"humidity":61.2,"rssi":-58,"fw_version":"1.0.0"}'
mosquitto_sub $P -t 'rack/+/cmd' -v          # leave running, then send an RPC from the dashboard
mosquitto_pub $P -t rack/rack01-act/cmd/ack -m '{"id":<ID_FROM_CMD>,"ok":true,"error":null}'
```

### 8.4 Test cases

| ID | Steps | Expected result |
|---|---|---|
| TC-01 | Run the unit tests (§8.1) | All tests pass |
| TC-02 | `mosquitto_sub -h <PI_IP> -t 'rack/#'` (no login) | Connection refused: not authorised |
| TC-03 | Publish fake telemetry (§8.3) | `rack01-main` appears under `rack-gateway` on CoreIOT with the values |
| TC-04 | Boot board #1 with the sensor connected | LCD and serial log show temperature and humidity every 3 s |
| TC-05 | Open `http://<BOARD1_IP>/` without login | Browser asks for a login (HTTP 401) |
| TC-06 | `curl -u <USER>:<PASS> http://<BOARD1_IP>/api/status` | JSON with current values |
| TC-07 | `curl -u <USER>:<PASS> -X POST -d '{"state":1}' http://<BOARD1_IP>/api/relay` | `{"ok":true,"relay_state":1}`; relay clicks; board #2 log shows `CMD` and `ACK ... OK` |
| TC-08 | Turn on the relay switch on the CoreIOT dashboard | Relay turns on; `relay_state` = true on the dashboard |
| TC-09 | Power off board #2, then send a relay command | Command fails with `no ESP-NOW ack from rack01-act`; `rack01-act` goes offline |
| TC-10 | Set shared attribute `temp_high` below room temperature | Alarm `RACK_MICROCLIMATE_ANOMALY` appears on CoreIOT |
| TC-11 | Unplug board #1 | After the MQTT keep-alive time, `rack01-main` becomes inactive on CoreIOT |
| TC-12 | OTA update 1.0.0 → 1.0.1 (§8.5) | `fw_state`: DOWNLOADING → DOWNLOADED → VERIFIED → UPDATING → UPDATED; `current_fw_version` = 1.0.1 |
| TC-13 | OTA with a wrong SHA-256 value | `fw_state` = FAILED; board keeps running 1.0.0 |

### 8.5 OTA test

1. Flash version `1.0.0` by USB (`FW_VERSION` in `YoloUNO_PlatformIO-ESP32_1/platformio.ini`).
2. Change `FW_VERSION` to `"1.0.1"` and build. The file is `YoloUNO_PlatformIO-ESP32_1/.pio/build/yolo_uno/firmware.bin`.
3. CoreIOT → OTA updates → Add package: title `rack01-main` (exact), version `1.0.1`, upload `firmware.bin`, checksum algorithm **SHA256**.
   To compute the value: Windows `certutil -hashfile firmware.bin SHA256`, Linux `sha256sum firmware.bin`.
4. Assign the package to device `rack01-main` (Device → Firmware).
5. Watch `fw_state` and the serial log (`[ota]` lines).

## 9. Five-minute demo

1. Show the hardware and the CoreIOT dashboard with live values.
2. Open the local web page on a phone. Log in. Switch the relay: the fan runs.
3. Switch the relay from the CoreIOT dashboard: the fan stops.
4. Lower `temp_high` on the dashboard: an alarm appears. Set it back.
5. Unplug board #2 and send a command: the dashboard shows the failure.
6. Run an OTA update 1.0.0 → 1.0.1 and show the new version.

## 10. Security notes

- No credentials are stored in the repository. Each user creates `secrets.h` and `.env` locally.
- The local broker refuses anonymous clients. Each device may only use its own topics.
- The gateway forwards commands only to devices listed in `GATEWAY_DEVICES`.
- MQTT on port 1883 and the web page on HTTP are not encrypted. On a shared network, tokens and passwords can be read. Use TLS (port 8883, `COREIOT_TLS=1`) where CoreIOT supports it.
- OTA checks SHA-256 integrity. It is not a signature: anyone with the device token and CoreIOT access can push firmware.

## 11. Known limitations

- The exported rule chain checks the thresholds and creates an alarm. It does not yet send the `setRelay` command, so the fan is switched by the dashboard or the web page, not automatically.
- ESP-NOW works only when board #2 uses the same channel as the router. Use a fixed router channel.
- `YoloUNO_PlatformIO-ESP32_2` builds with `USE_MOCK_HARDWARE=1` by default. Then the relay pin is not driven (see §6.3).
- The Modbus RS485 sensor module (`modbus_sensor.*`) is included but is not used by the main loop.

## 12. Credits

- YoloUNO PlatformIO board template (course material).
- DHT20 driver by Rob Tillaart, https://github.com/RobTillaart/DHT20.
- LiquidCrystal_I2C driver (third-party library).
- Libraries: PubSubClient, ArduinoJson, ModbusMaster, Adafruit NeoPixel (firmware); paho-mqtt, python-dotenv, pytest (gateway).
- Parts of the code and documentation were written with AI assistance (Claude).
