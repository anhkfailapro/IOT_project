"""
LocalGateway.py
===============
GROUP 2: LOCAL HARDWARE IOT GATEWAY (ESP32-S3 YOLOUNO VIA UART/BLE)
Microclimate, Dew-Point Condensation & Cooling Fan Telemetry Bridge.

Key Capabilities:
1. Physical UART serial communication with ESP32-S3 (YoloUNO) over USB cable (or BLE wireless).
2. Auto-detection of USB Serial ports (CP210x, CH340, USB CDC, ESP32) with automatic cable reconnection.
3. Integrates SQLite WAL offline buffer (OfflineBufferRepository) to prevent data loss.
4. Bridges telemetry to CoreIOT (ThingsBoard) Cloud over MQTT QoS 1.
5. Listens for CoreIOT RPC commands (e.g., setFanSpeed / fan_speed) and dispatches them over UART/BLE.
6. Hosts Embedded Web Local Monitor UI on Port 5050 for local station monitoring.
Strictly English logs, UI, and comments. Zero icons or emojis.
"""

import argparse
import asyncio
import hashlib
import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import paho.mqtt.client as mqtt
import serial
import serial.tools.list_ports

# BLE GATT configuration matching 01_Firmware_EndNode
BLE_DEFAULT_DEVICE_NAME = "YoloUNO_Microclimate"
BLE_SERVICE_UUID = "4fafc201-1fb5-459e-8fcc-c5c9c331914b"
BLE_CHAR_TELEMETRY_UUID = "beb5483e-36e1-4688-b7f5-ea07361b26a8"
BLE_CHAR_COMMAND_UUID = "1c95d5e3-d8f7-413a-bf3d-7a2e5d7be87e"

# Ensure project root is in sys.path for modular imports
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    from ui.gateway_infrastructure import EmbeddedWebMonitor, OfflineBufferRepository
    from ui.isolation_detector import IsolationDetector
except ImportError:
    from gateway_infrastructure import EmbeddedWebMonitor, OfflineBufferRepository
    from isolation_detector import IsolationDetector

# UART defaults
DEFAULT_BAUDRATE = 115200
DEFAULT_PORT = "COM3" if sys.platform == "win32" else "/dev/ttyUSB0"
WEB_PORT = 5050
DEFAULT_OTA_DELAY_SEC = float(os.getenv("OTA_DELAY_SEC", "60"))

# CoreIOT Cloud Broker configuration
BROKER_ADDRESS = "app.coreiot.io"
BROKER_PORT = 1883
ACCESS_TOKEN = "I8m6HgjoiBRjLZ7wBt6A"
DEFAULT_DEVICE_NAME = "Microclimate_Gateway"

# Topics (Supports both ThingsBoard Gateway API and Device API)
TELEMETRY_TOPIC = "v1/devices/me/telemetry"
RPC_REQUEST_TOPIC = "v1/devices/me/rpc/request/+"
GATEWAY_TELEMETRY_TOPIC = "v1/gateway/telemetry"
GATEWAY_RPC_TOPIC = "v1/gateway/rpc"

# Microclimate & condensation thresholds aligned with firmware/detector
TEMP_ALARM_THRESHOLD_C = 33.0
TEMP_CLEAR_THRESHOLD_C = 32.0
HUMIDITY_ALARM_THRESHOLD = 85.0
HUMIDITY_CLEAR_THRESHOLD = 80.0
DEW_SPREAD_DANGER_C = 2.5
DEW_SPREAD_CLEAR_C = 3.5


def compute_dew_point_c(temp_c: float, hum_pct: float) -> float:
    """Magnus approximation for dew point temperature in Celsius."""
    h_clamped = max(1.0, min(100.0, hum_pct))
    a = 17.625
    b = 243.04
    gamma = (a * temp_c) / (b + temp_c) + math.log(h_clamped / 100.0)
    return round((b * gamma) / (a - gamma), 2)


def parse_uart_payload(line: Any) -> Optional[Dict[str, Any]]:
    """Parse UART/BLE telemetry lines supporting JSON and legacy text formats."""
    if not line:
        return None
    if isinstance(line, bytes):
        line = line.decode("utf-8", errors="ignore")
    elif not isinstance(line, str):
        return None
    cleaned = line.strip()
    if not cleaned:
        return None

    # 1. Standard JSON string from 01_Firmware_EndNode
    if cleaned.startswith("{") and cleaned.endswith("}"):
        try:
            data = json.loads(cleaned)
            if not isinstance(data, dict):
                return None
            if any(isinstance(v, float) and not math.isfinite(v) for v in data.values()):
                return None

            if "temp" in data and "temperature" not in data:
                data["temperature"] = data["temp"]
            elif "temperature" in data and "temp" not in data:
                data["temp"] = data["temperature"]

            if "humi" in data and "humidity" not in data:
                data["humidity"] = data["humi"]
            elif "humidity" in data and "humi" not in data:
                data["humi"] = data["humidity"]

            if "risk" in data and "tinyml_risk" not in data:
                data["tinyml_risk"] = data["risk"]

            temp_val = float(data.get("temperature", 27.0) or 27.0)
            hum_val = float(data.get("humidity", 60.0) or 60.0)

            if "dew_point" not in data:
                data["dew_point"] = compute_dew_point_c(temp_val, hum_val)
            if "dew_spread" not in data:
                data["dew_spread"] = round(temp_val - float(data["dew_point"]), 2)
            if "fan_speed" not in data:
                data["fan_speed"] = 0
            if "alert" not in data:
                data["alert"] = 0

            return data
        except (json.JSONDecodeError, ValueError, TypeError):
            pass

    # 2. Legacy text log fallback
    m = re.search(
        r'Temp(?:erature)?:\s*([\d\.\-]+|nan|NAN).*?Hum(?:idity)?:\s*([\d\.\-]+|nan|NAN)%?(?:.*?Risk:\s*([\d\.\-]+))?(?:.*?Fan:\s*(\d+)%?)?',
        cleaned,
        re.IGNORECASE,
    )
    if m:
        try:
            temp_val = float(m.group(1))
            if not math.isfinite(temp_val):
                temp_val = 27.0
        except ValueError:
            temp_val = 27.0
        try:
            hum_val = float(m.group(2))
            if not math.isfinite(hum_val):
                hum_val = 60.0
        except ValueError:
            hum_val = 60.0

        dew_pt = compute_dew_point_c(temp_val, hum_val)
        dew_sp = round(temp_val - dew_pt, 2)
        payload: Dict[str, Any] = {
            "temp": temp_val,
            "temperature": temp_val,
            "humi": hum_val,
            "humidity": hum_val,
            "dew_point": dew_pt,
            "dew_spread": dew_sp,
            "fan_speed": int(m.group(4)) if m.group(4) else 0,
            "alert": 0,
        }
        if m.group(3):
            try:
                payload["tinyml_risk"] = float(m.group(3))
            except ValueError:
                pass
        return payload

    return None


class HardwareSerialAdapter:
    """Manages UART serial connectivity to the physical YoloUNO ESP32-S3 board."""

    def __init__(self, port_name: Optional[str] = None, baudrate: int = DEFAULT_BAUDRATE):
        self.port_name = port_name
        self.baudrate = baudrate
        self.ser: Optional[serial.Serial] = None
        self.lock = threading.Lock()

    def auto_detect_port(self) -> str:
        """Scan available serial ports for ESP32/CH340/CP210x USB bridge descriptors."""
        ports = list(serial.tools.list_ports.comports())
        for p in ports:
            desc = (p.description or "").upper()
            hwid = (p.hwid or "").upper()
            if any(k in desc or k in hwid for k in ["ESP32", "CH340", "CP210", "UART", "USB SERIAL", "303A"]):
                print(f"[UART Auto-detect] Identified IoT board at {p.device} ({p.description})")
                return p.device
        if ports:
            print(f"[UART Auto-detect] No specific signature matched. Defaulting to first port: {ports[0].device}")
            return ports[0].device
        return DEFAULT_PORT

    def open(self) -> bool:
        """Open the serial port connection."""
        target_port = self.port_name or self.auto_detect_port()
        with self.lock:
            try:
                self.ser = serial.Serial(target_port, self.baudrate, timeout=1.0)
                try:
                    self.ser.dtr = True
                    self.ser.rts = True
                except Exception:
                    pass
                self.ser.reset_input_buffer()
                print(f"[UART Serial] Opened port {target_port} at {self.baudrate} baud.")
                return True
            except Exception as e:
                print(f"[UART Serial] Port {target_port} currently unavailable: {e}")
                self.ser = None
                return False

    def read_line(self) -> Optional[str]:
        """Read a single line from the serial connection."""
        with self.lock:
            if not self.ser or not self.ser.is_open:
                return None
            try:
                line = self.ser.readline().decode("utf-8", errors="ignore").strip()
                return line if line else None
            except Exception as e:
                print(f"[UART Read Error] {e}")
                self.close()
                return None

    def write_command(self, cmd: dict) -> bool:
        """Serialize and transmit a JSON command payload down to ESP32-S3 over UART."""
        with self.lock:
            if not self.ser or not self.ser.is_open:
                print("[UART Write Error] Serial port is not open. Command dropped.")
                return False
            try:
                msg = json.dumps(cmd) + "\n"
                self.ser.write(msg.encode("utf-8"))
                self.ser.flush()
                print(f"[UART Serial TX -> ESP32-S3] {msg.strip()}")
                return True
            except Exception as e:
                print(f"[UART Write Error] Serial transmit failure: {e}")
                return False

    def close(self):
        with self.lock:
            if self.ser and self.ser.is_open:
                try:
                    self.ser.close()
                except Exception:
                    pass
            self.ser = None


class BLEGatewayAdapter:
    """Manages BLE wireless connectivity to ESP32-S3 YoloUNO using Bleak."""

    def __init__(self, target_name: str = BLE_DEFAULT_DEVICE_NAME, target_mac: Optional[str] = None):
        self.target_name = target_name
        self.target_mac = target_mac
        self.rx_queue: queue.Queue = queue.Queue(maxsize=200)
        self.tx_queue: queue.Queue = queue.Queue()
        self.loop: Optional[asyncio.AbstractEventLoop] = None
        self.thread: Optional[threading.Thread] = None
        self.running = False
        self.connected = False
        self.lock = threading.Lock()

    def start(self):
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._run_loop, daemon=True, name="BLEAdapterWorker")
        self.thread.start()

    def _run_loop(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._ble_worker())
        except Exception as e:
            print(f"[BLE Worker Exception] {e}")
        finally:
            if self.loop and not self.loop.is_closed():
                self.loop.close()

    async def _ble_worker(self):
        from bleak import BleakClient, BleakScanner

        print(f"[BLE Adapter] Wireless BLE worker initialized. Target: '{self.target_name}'")
        while self.running:
            try:
                device = None
                if self.target_mac:
                    print(f"[BLE Scanner] Scanning for device address {self.target_mac}...")
                    device = await BleakScanner.find_device_by_address(self.target_mac, timeout=6.0)
                else:
                    print(f"[BLE Scanner] Scanning for BLE device named '{self.target_name}'...")
                    device = await BleakScanner.find_device_by_filter(
                        lambda d, ad: (d.name and self.target_name.lower() in d.name.lower())
                        or (ad.local_name and self.target_name.lower() in ad.local_name.lower())
                        or (BLE_SERVICE_UUID.lower() in [u.lower() for u in (ad.service_uuids or [])]),
                        timeout=5.0,
                    )

                if not device:
                    print(f"[BLE Scanner] Device '{self.target_name}' not found. Retrying in 3.0s...")
                    await asyncio.sleep(3.0)
                    continue

                dev_title = device.name or getattr(device, "address", "ESP32-S3")
                print(f"[BLE Adapter] Discovered '{dev_title}' [{device.address}]. Establishing connection...")

                disconnected_event = asyncio.Event()

                def _on_disconnect(client):
                    print(f"\n[BLE Adapter] Connection lost with {dev_title}. Will attempt automatic reconnect...")
                    with self.lock:
                        self.connected = False
                    disconnected_event.set()

                async with BleakClient(device, disconnected_callback=_on_disconnect, timeout=10.0) as client:
                    with self.lock:
                        self.connected = True
                    print(f"[BLE Adapter] SUCCESS: Connected to {dev_title} [{device.address}]")

                    def _notification_callback(sender, data: bytearray):
                        text = data.decode("utf-8", errors="ignore").strip()
                        if text:
                            try:
                                self.rx_queue.put_nowait(text)
                            except queue.Full:
                                try:
                                    self.rx_queue.get_nowait()
                                    self.rx_queue.put_nowait(text)
                                except Exception:
                                    pass

                    await client.start_notify(BLE_CHAR_TELEMETRY_UUID, _notification_callback)
                    print(f"[BLE Adapter] Subscribed to Telemetry (UUID: {BLE_CHAR_TELEMETRY_UUID}). Streaming active.")

                    while self.running and client.is_connected and not disconnected_event.is_set():
                        while not self.tx_queue.empty():
                            try:
                                cmd_str = self.tx_queue.get_nowait()
                                await client.write_gatt_char(BLE_CHAR_COMMAND_UUID, cmd_str.encode("utf-8"), response=False)
                                print(f"[BLE Adapter TX -> ESP32-S3] {cmd_str.strip()}")
                                self.tx_queue.task_done()
                            except Exception as tx_err:
                                print(f"[BLE Adapter TX Error] Command write failed: {tx_err}")

                        await asyncio.sleep(0.05)

                    with self.lock:
                        self.connected = False

                    try:
                        await client.stop_notify(BLE_CHAR_TELEMETRY_UUID)
                    except Exception:
                        pass

            except Exception as e:
                print(f"[BLE Adapter Exception] {e}")
                with self.lock:
                    self.connected = False
                await asyncio.sleep(3.0)

    def open(self) -> bool:
        if not self.running:
            self.start()
        return True

    def read_line(self, timeout: float = 0.5) -> Optional[str]:
        try:
            return self.rx_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def write_command(self, cmd: dict) -> bool:
        if not self.is_connected():
            print("[BLE Write Error] BLE client not connected. Command dropped.")
            return False
        try:
            msg = json.dumps(cmd) + "\n"
            self.tx_queue.put(msg)
            return True
        except Exception as e:
            print(f"[BLE Write Error] {e}")
            return False

    def is_connected(self) -> bool:
        with self.lock:
            return self.connected

    def close(self):
        self.running = False
        with self.lock:
            self.connected = False


class LocalHardwareGateway:
    def __init__(
        self,
        transport: str = "serial",
        serial_port: Optional[str] = None,
        baudrate: int = DEFAULT_BAUDRATE,
        ble_name: str = BLE_DEFAULT_DEVICE_NAME,
        ble_mac: Optional[str] = None,
        web_port: int = WEB_PORT,
        broker: str = BROKER_ADDRESS,
        token: str = ACCESS_TOKEN,
        device_name: str = DEFAULT_DEVICE_NAME,
        use_gateway_api: bool = False,
        esp32_ip: Optional[str] = None,
        ota_delay_sec: float = DEFAULT_OTA_DELAY_SEC,
    ):
        # 1. Offline storage repository (SQLite WAL)
        self.db_path = PROJECT_ROOT / "gateway_hardware_buffer.db"
        self.buffer_repo = OfflineBufferRepository(self.db_path)

        # 2. Transport Adapter (BLE or UART)
        self.transport = transport.lower()
        if self.transport == "ble":
            self.adapter = BLEGatewayAdapter(target_name=ble_name, target_mac=ble_mac)
        else:
            self.adapter = HardwareSerialAdapter(serial_port, baudrate)
        self.serial_adapter = self.adapter

        # 3. Asynchronous Command Queue
        self.command_queue = queue.Queue()

        # 4. Broker configuration
        self.broker = broker
        self.token = token
        self.device_name = device_name
        self.use_gateway_api = use_gateway_api

        # 5. Real-time microclimate telemetry snapshot & dynamic thresholds
        self.detector = IsolationDetector()
        self.telemetry_lock = threading.Lock()
        self.temp_threshold: float = TEMP_ALARM_THRESHOLD_C
        self.humidity_threshold: float = HUMIDITY_ALARM_THRESHOLD
        self.active_threshold_target: str = "temp"

        gw_label = f"Wireless BLE ({ble_name})" if self.transport == "ble" else "Hardware (UART ESP32-S3)"
        self.latest_telemetry: Dict[str, Any] = {
            "temp": 0.0,
            "temperature": 0.0,
            "humi": 0.0,
            "humidity": 0.0,
            "dew_point": 0.0,
            "dew_spread": 0.0,
            "fan_speed": 0,
            "temp_threshold": self.temp_threshold,
            "humidity_threshold": self.humidity_threshold,
            "tinyml_risk": 0.0,
            "risk_label": "SAFE",
            "alert": 0,
            "fw_version": "1.0.1",
            "wifi_status": "DISCONNECTED / NO_IP",
            "is_anomaly": 0,
            "anomaly_score": 0.0,
            "timestamp": time.time(),
            "last_seen": 0,
            "cloud_connected": False,
            "buffer_count": 0,
            "gateway_type": gw_label,
        }
        self.local_alarm_active = False
        self._hazard_alarm_active = False
        self._prev_anomaly_state: Optional[int] = None
        self._last_logged_fan_speed: Optional[int] = None

        # 6. CoreIOT / ThingsBoard MQTT Client & OTA state
        self.current_fw_title = "yolo_uno_v101"
        self.current_fw_version = "1.0.1"
        self.esp32_ip: Optional[str] = esp32_ip
        self.ota_updating = False
        self.ota_startup_delay_sec = max(0.0, float(ota_delay_sec))
        self._pending_ota_pkg: Optional[Tuple[str, str, Dict[str, Any]]] = None
        self._ota_delay_timer: Optional[threading.Timer] = None
        self.last_alert_dispatch_ts = 0.0

        try:
            self.mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1, client_id="Microclimate_HwGateway")
        except AttributeError:
            self.mqtt_client = mqtt.Client(client_id="Microclimate_HwGateway")

        self.mqtt_client.username_pw_set(self.token)
        self.mqtt_client.on_connect = self.on_mqtt_connect
        self.mqtt_client.on_disconnect = self.on_mqtt_disconnect
        self.mqtt_client.on_message = self.on_mqtt_message

        # 7. Embedded Web Local Monitor
        self.web_port = web_port
        self.web_monitor = EmbeddedWebMonitor(host="0.0.0.0", port=web_port)
        self.running = False

    def _get_device_fw_and_wifi_status(self) -> Tuple[str, str]:
        """Return (current_firmware, wifi_status) safely from telemetry and gateway state."""
        with self.telemetry_lock:
            snap = dict(self.latest_telemetry)
            cur_fw = (
                snap.get("fw_version")
                or snap.get("firmware")
                or self.current_fw_version
                or "1.0.1"
            )
            esp_ip = snap.get("ip") or snap.get("wifi_ip") or self.esp32_ip
            if esp_ip and str(esp_ip).strip().lower() not in ("", "none", "0.0.0.0"):
                wifi_state = f"CONNECTED ({esp_ip})"
            elif snap.get("wifi_connected") or snap.get("wifi") is True:
                wifi_state = "CONNECTED (NO_IP)"
            else:
                wifi_state = "DISCONNECTED / NO_IP"
        return str(cur_fw), wifi_state

    def _publish_thresholds_to_cloud(self):
        with self.telemetry_lock:
            t_th = self.temp_threshold
            h_th = self.humidity_threshold
            self.latest_telemetry["temp_threshold"] = t_th
            self.latest_telemetry["humidity_threshold"] = h_th
        payload = {"temp_threshold": t_th, "humidity_threshold": h_th}
        try:
            self.mqtt_client.publish(TELEMETRY_TOPIC, json.dumps(payload), qos=1)
            self.mqtt_client.publish("v1/devices/me/attributes", json.dumps(payload), qos=1)
        except Exception as e:
            print(f"[CoreIOT Threshold Sync Error] {e}")

    # --- CoreIOT MQTT Callbacks ---
    def on_mqtt_connect(self, client, userdata, flags, rc):
        cur_fw, wifi_state = self._get_device_fw_and_wifi_status()
        if rc == 0:
            print(f"\n[CoreIOT Cloud] Connected successfully to {self.broker} (current_fw={cur_fw}, wifi_status={wifi_state})")
            with self.telemetry_lock:
                self.latest_telemetry["cloud_connected"] = True
            if self.use_gateway_api:
                client.subscribe(GATEWAY_RPC_TOPIC)
                print(f"[CoreIOT Cloud] Subscribed to Gateway RPC topic: {GATEWAY_RPC_TOPIC}")
            client.subscribe(RPC_REQUEST_TOPIC)
            print(f"[CoreIOT Cloud] Subscribed to Device RPC topic: {RPC_REQUEST_TOPIC}")
            client.subscribe("v1/devices/me/attributes")
            client.subscribe("v1/devices/me/attributes/response/+")
            client.publish(
                "v1/devices/me/attributes/request/1",
                json.dumps({
                    "sharedKeys": "fw_title,fw_version,fw_checksum,fw_checksum_algorithm,fw_size,fw_tag,temp_threshold,humidity_threshold"
                }),
            )
            client.publish(
                TELEMETRY_TOPIC,
                json.dumps({
                    "current_fw_title": self.current_fw_title,
                    "current_fw_version": self.current_fw_version,
                    "wifi_status": wifi_state,
                    "fw_state": "UPDATED",
                    "temp_threshold": self.temp_threshold,
                    "humidity_threshold": self.humidity_threshold,
                }),
            )
            print(
                f"[CoreIOT Cloud] Initialized OTA & Threshold state "
                f"(current_fw={cur_fw}, wifi_status={wifi_state}, "
                f"TempTh={self.temp_threshold}, HumiTh={self.humidity_threshold})"
            )
        else:
            print(f"[CoreIOT Cloud] Connection failed with result code {rc} (current_fw={cur_fw}, wifi_status={wifi_state})")
            with self.telemetry_lock:
                self.latest_telemetry["cloud_connected"] = False

    def on_mqtt_disconnect(self, client, userdata, rc):
        cur_fw, wifi_state = self._get_device_fw_and_wifi_status()
        print(
            f"\n[CoreIOT Cloud] Connection lost (code: {rc}, current_fw={cur_fw}, wifi_status={wifi_state}). "
            "Switching to local offline buffering mode."
        )
        with self.telemetry_lock:
            self.latest_telemetry["cloud_connected"] = False

    def sensor_alarm_active(self) -> bool:
        with self.telemetry_lock:
            return self.local_alarm_active

    def update_sensor_alarm_state(self, payload: Dict[str, Any]):
        temperature = float(payload.get("temperature", payload.get("temp", 27.0)) or 27.0)
        humidity = float(payload.get("humidity", payload.get("humi", 60.0)) or 60.0)
        dew_spread = float(payload.get("dew_spread", 6.0) or 6.0)
        alert_flag = int(payload.get("alert", 0) or 0)
        with self.telemetry_lock:
            t_alarm = self.temp_threshold
            t_clear = min(TEMP_CLEAR_THRESHOLD_C, t_alarm - 1.0)
            h_alarm = self.humidity_threshold
            h_clear = min(HUMIDITY_CLEAR_THRESHOLD, h_alarm - 5.0)

            previous = self.local_alarm_active
            if not self._hazard_alarm_active and (
                temperature >= t_alarm
                or humidity >= h_alarm
                or dew_spread <= DEW_SPREAD_DANGER_C
                or alert_flag == 1
            ):
                self._hazard_alarm_active = True
            elif self._hazard_alarm_active and (
                temperature <= t_clear
                and humidity <= h_clear
                and dew_spread >= DEW_SPREAD_CLEAR_C
                and alert_flag == 0
            ):
                self._hazard_alarm_active = False
            self.local_alarm_active = self._hazard_alarm_active
            return self.local_alarm_active, self.local_alarm_active != previous

    def rpc_state(self, method: str):
        if method in ("getFanSpeed", "getFan"):
            with self.telemetry_lock:
                return int(self.latest_telemetry.get("fan_speed", 0))
        if method in ("getTempThreshold", "getTemp"):
            with self.telemetry_lock:
                return float(self.temp_threshold)
        if method in ("getHumidityThreshold", "getHumiThreshold", "getHumi"):
            with self.telemetry_lock:
                return float(self.humidity_threshold)
        if method == "getState":
            with self.telemetry_lock:
                if self.active_threshold_target == "humidity":
                    return float(self.humidity_threshold)
                return float(self.temp_threshold)
        return None

    def _extract_number(self, params: Any) -> Optional[float]:
        if isinstance(params, (int, float)) and not isinstance(params, bool):
            return float(params)
        if isinstance(params, dict):
            for k in ("value", "temp_threshold", "humidity_threshold", "threshold", "delta", "step"):
                if k in params and params[k] is not None:
                    num = self._extract_number(params[k])
                    if num is not None:
                        return num
            return None
        if isinstance(params, str):
            s = params.strip()
            try:
                return float(s)
            except ValueError:
                m = re.search(r"[-+]?\d+(?:\.\d+)?", s)
                if m:
                    return float(m.group(0))
        return None

    def rpc_command(self, method: str, params) -> Dict[str, Any]:
        if method in ("setFanSpeed", "fan_speed", "manualSetFanSpeed", "fan"):
            val_num = self._extract_number(params)
            if val_num is None:
                return {}
            val = max(-1, min(100, int(val_num)))
            return {"fan_speed": val}

        if method in ("setTempThreshold", "setTemp", "setState"):
            num = self._extract_number(params)
            if num is None:
                return {}
            with self.telemetry_lock:
                if method == "setState" and self.active_threshold_target == "humidity":
                    new_h = self.humidity_threshold + num if abs(num) <= 5.0 and num != self.humidity_threshold else num
                    self.humidity_threshold = round(max(10.0, min(100.0, float(new_h))), 2)
                else:
                    self.active_threshold_target = "temp"
                    new_t = self.temp_threshold + num if abs(num) <= 5.0 and num != self.temp_threshold else num
                    self.temp_threshold = round(max(5.0, min(80.0, float(new_t))), 2)
            self._publish_thresholds_to_cloud()
            print(
                f"[Threshold Updated] temp_threshold={self.temp_threshold}, "
                f"humidity_threshold={self.humidity_threshold}"
            )
            return {"temp_threshold": self.temp_threshold}

        if method in ("setHumidityThreshold", "setHumiThreshold", "setHumi"):
            num = self._extract_number(params)
            if num is None:
                return {}
            with self.telemetry_lock:
                self.active_threshold_target = "humidity"
                new_h = self.humidity_threshold + num if abs(num) <= 5.0 and num != self.humidity_threshold else num
                self.humidity_threshold = round(max(10.0, min(100.0, float(new_h))), 2)
            self._publish_thresholds_to_cloud()
            print(
                f"[Threshold Updated] temp_threshold={self.temp_threshold}, "
                f"humidity_threshold={self.humidity_threshold}"
            )
            return {"humidity_threshold": self.humidity_threshold}

        return {}

    def on_mqtt_message(self, client, userdata, msg):
        """Process RPC control messages or OTA/Threshold shared attributes from CoreIOT."""
        try:
            if msg.topic == GATEWAY_RPC_TOPIC:
                rpc_data = json.loads(msg.payload.decode("utf-8"))
                target_dev = rpc_data.get("device", self.device_name)
                data_obj = rpc_data.get("data", {})
                req_id = data_obj.get("id")
                method = data_obj.get("method")
                params = data_obj.get("params")
                print(f"\n[CoreIOT Gateway RPC] Cloud Command: {method}({params}) [Device: {target_dev}, ID: {req_id}]")
                self._dispatch_rpc_response(client, msg.topic, method, params, target_dev, req_id)

            elif msg.topic.startswith("v1/devices/me/rpc/request/"):
                req_id = msg.topic.split("/")[-1]
                rpc_data = json.loads(msg.payload.decode("utf-8"))
                method = rpc_data.get("method")
                params = rpc_data.get("params")
                print(f"\n[CoreIOT Device RPC] Cloud Command: {method}({params}) [ReqID: {req_id}]")
                self._dispatch_rpc_response(client, msg.topic, method, params, None, req_id)

            elif msg.topic == "v1/devices/me/attributes" or msg.topic.startswith("v1/devices/me/attributes/response/"):
                try:
                    attr_data = json.loads(msg.payload.decode("utf-8"))
                    shared = attr_data.get("shared", attr_data)
                    updated_th = False
                    with self.telemetry_lock:
                        if "temp_threshold" in shared:
                            self.temp_threshold = round(max(5.0, min(80.0, float(shared["temp_threshold"]))), 2)
                            self.latest_telemetry["temp_threshold"] = self.temp_threshold
                            updated_th = True
                        if "humidity_threshold" in shared:
                            self.humidity_threshold = round(max(10.0, min(100.0, float(shared["humidity_threshold"]))), 2)
                            self.latest_telemetry["humidity_threshold"] = self.humidity_threshold
                            updated_th = True
                    if updated_th:
                        print(
                            f"[CoreIOT Threshold Attr] Synced temp_threshold={self.temp_threshold}, "
                            f"humidity_threshold={self.humidity_threshold}"
                        )
                    self.handle_ota_attributes(shared)
                except Exception as e:
                    print(f"[CoreIOT Attribute Error] Failed processing attributes: {e}")

        except Exception as e:
            print(f"[CoreIOT RPC Error] Error decoding RPC command: {e}")

    # --- CoreIOT Web OTA Handlers ---
    def handle_ota_attributes(self, shared: Dict[str, Any]):
        """Detect and handle firmware packages assigned from Web CoreIOT/ThingsBoard."""
        fw_title = shared.get("fw_title")
        fw_version = shared.get("fw_version")
        if not fw_title or not fw_version:
            return
        cur_fw, wifi_state = self._get_device_fw_and_wifi_status()
        if str(fw_version) == str(self.current_fw_version):
            return
        if self.ota_updating:
            print(
                f"[CoreIOT OTA] Update already running. Skipping {fw_title} v{fw_version} "
                f"(current_fw={cur_fw}, wifi_status={wifi_state})."
            )
            return

        print("\n=======================================================")
        print("[CoreIOT Web OTA] New firmware package assigned from Web UI!")
        print(f"Current FW : {cur_fw} | Wi-Fi Status: {wifi_state}")
        print(f"Target FW  : {fw_title} v{fw_version} | Size: {shared.get('fw_size')} bytes")
        print(f"Checksum   : {shared.get('fw_checksum')} ({shared.get('fw_checksum_algorithm')})")
        print("=======================================================\n")

        self._pending_ota_pkg = (str(fw_title), str(fw_version), dict(shared))

        if self.ota_startup_delay_sec > 0:
            if self._ota_delay_timer is not None:
                self._ota_delay_timer.cancel()
            print(
                f"[CoreIOT OTA] Waiting {self.ota_startup_delay_sec:.0f}s before starting OTA "
                f"{fw_title} v{fw_version} (current_fw={cur_fw}, wifi_status={wifi_state})..."
            )
            self._ota_delay_timer = threading.Timer(
                self.ota_startup_delay_sec,
                self._run_pending_ota_if_idle,
            )
            self._ota_delay_timer.daemon = True
            self._ota_delay_timer.start()
        else:
            print(
                f"[CoreIOT OTA] Delay is 0 -> Holding {fw_title} v{fw_version} until manual trigger "
                f"(current_fw={cur_fw}, wifi_status={wifi_state})..."
            )

    def _run_pending_ota_if_idle(self):
        if self.ota_updating or not self._pending_ota_pkg:
            return
        fw_title, fw_version, shared = self._pending_ota_pkg
        cur_fw, wifi_state = self._get_device_fw_and_wifi_status()
        print(
            f"[CoreIOT OTA] Delay elapsed ({self.ota_startup_delay_sec:.0f}s). "
            f"Starting OTA {fw_title} v{fw_version} (current_fw={cur_fw}, wifi_status={wifi_state})..."
        )
        self._perform_ota_update(fw_title, fw_version, shared)

    def trigger_manual_ota(
        self, fw_title: Optional[str] = None, fw_version: Optional[str] = None
    ) -> Dict[str, Any]:
        """Trigger OTA update on demand (from Web UI button or /api/ota/trigger)."""
        cur_fw, wifi_state = self._get_device_fw_and_wifi_status()
        if self.ota_updating:
            return {
                "ok": False,
                "message": "OTA is already running.",
                "current_fw": cur_fw,
                "wifi_status": wifi_state,
            }

        if self._ota_delay_timer is not None:
            self._ota_delay_timer.cancel()
            self._ota_delay_timer = None

        pending_title, pending_ver, pending_shared = (
            self._pending_ota_pkg if self._pending_ota_pkg else ("yolo_firmware", "1.0.2", {})
        )
        target_title = str(fw_title or pending_title)
        target_ver = str(fw_version or pending_ver)
        shared = dict(pending_shared)
        shared.setdefault("fw_title", target_title)
        shared.setdefault("fw_version", target_ver)

        print(
            f"\n[CoreIOT OTA] Manual OTA triggered for {target_title} v{target_ver} "
            f"(current_fw={cur_fw}, wifi_status={wifi_state})"
        )
        threading.Thread(
            target=self._perform_ota_update,
            args=(target_title, target_ver, shared),
            daemon=True,
        ).start()
        return {
            "ok": True,
            "message": f"Started OTA {target_title} v{target_ver}",
            "current_fw": cur_fw,
            "wifi_status": wifi_state,
        }

    def _find_espota_script(self) -> Optional[str]:
        """Locate espota.py from PlatformIO or Arduino cache."""
        env_espota = os.environ.get("ESPOTA_PATH")
        if env_espota and os.path.isfile(env_espota):
            return env_espota

        pio_candidates = list(Path.home().glob(".platformio/**/espota.py"))
        if pio_candidates:
            return str(pio_candidates[0])

        for root in (Path.home() / "AppData" / "Local" / "Arduino15", Path.home() / ".arduino15", PROJECT_ROOT):
            if root.exists():
                for candidate in root.rglob("espota.py"):
                    return str(candidate)

        return shutil.which("espota.py")

    def _perform_ota_update(self, fw_title: str, fw_version: str, shared: Dict[str, Any]):
        """Download firmware from CoreIOT, verify checksum, and flash ESP32-S3 via ArduinoOTA."""
        self.ota_updating = True
        try:
            cur_fw, wifi_state = self._get_device_fw_and_wifi_status()
            print(
                f"[CoreIOT OTA] Step 1/4: Notifying CoreIOT: DOWNLOADING... "
                f"(current_fw={cur_fw}, wifi_status={wifi_state})"
            )
            self.mqtt_client.publish(
                TELEMETRY_TOPIC,
                json.dumps({
                    "current_fw_title": fw_title,
                    "current_fw_version": cur_fw,
                    "wifi_status": wifi_state,
                    "fw_state": "DOWNLOADING",
                }),
                qos=1,
            )
            self.buffer_repo.insert_event(
                category="OTA",
                severity="INFO",
                message=(
                    f"Downloading firmware {fw_title} v{fw_version} "
                    f"(current_fw={cur_fw}, wifi_status={wifi_state})"
                ),
                meta={
                    "fw_title": fw_title,
                    "fw_version": fw_version,
                    "current_fw": cur_fw,
                    "wifi_status": wifi_state,
                },
            )

            q_title = urllib.parse.quote(fw_title)
            q_ver = urllib.parse.quote(fw_version)
            if self.broker in ("localhost", "127.0.0.1"):
                download_url = f"http://{self.broker}:9090/api/v1/{self.token}/firmware?title={q_title}&version={q_ver}"
            else:
                download_url = f"https://{self.broker}/api/v1/{self.token}/firmware?title={q_title}&version={q_ver}"

            print(f"[CoreIOT OTA] Downloading firmware binary from: {download_url}")
            ota_dir = PROJECT_ROOT.parent / "01_Firmware_EndNode" / ".pio" / "build" / "yolo_uno_v101"
            ota_dir.mkdir(parents=True, exist_ok=True)
            fw_file = ota_dir / "firmware_ota.bin"

            req = urllib.request.Request(download_url, headers={"User-Agent": "CoreIOT-LocalGateway/1.0"})
            with urllib.request.urlopen(req, timeout=45) as response, open(fw_file, "wb") as f:
                shutil.copyfileobj(response, f)

            downloaded_size = fw_file.stat().st_size
            print(f"[CoreIOT OTA] Step 2/4: Downloaded {downloaded_size} bytes to {fw_file}")

            expected_checksum = shared.get("fw_checksum")
            checksum_algo = str(shared.get("fw_checksum_algorithm") or "SHA256").strip().upper()
            if expected_checksum:
                if checksum_algo in ("SHA256", "SHA-256", "SHA_256"):
                    hasher = hashlib.sha256()
                elif checksum_algo == "MD5":
                    hasher = hashlib.md5()
                else:
                    raise RuntimeError(f"Unsupported OTA checksum algorithm: {checksum_algo}")
                with open(fw_file, "rb") as f_chk:
                    while chunk := f_chk.read(65536):
                        hasher.update(chunk)
                actual_checksum = hasher.hexdigest().lower()
                if actual_checksum != str(expected_checksum).strip().lower():
                    raise RuntimeError(
                        f"Checksum mismatch ({checksum_algo}): expected {expected_checksum}, got {actual_checksum}"
                    )
                print(f"[CoreIOT OTA] Checksum verified ({checksum_algo}): {actual_checksum}")

            self.mqtt_client.publish(TELEMETRY_TOPIC, json.dumps({"fw_state": "DOWNLOADED"}), qos=1)
            self.mqtt_client.publish(TELEMETRY_TOPIC, json.dumps({"fw_state": "VERIFIED"}), qos=1)
            self.buffer_repo.insert_event(
                category="OTA",
                severity="INFO",
                message=(
                    f"Checksum verified ({checksum_algo}) for {fw_title} v{fw_version} "
                    f"(current_fw={cur_fw}, wifi_status={wifi_state})"
                ),
                meta={
                    "fw_title": fw_title,
                    "fw_version": fw_version,
                    "current_fw": cur_fw,
                    "wifi_status": wifi_state,
                    "bytes": downloaded_size,
                },
            )

            print(
                f"[CoreIOT OTA] Step 3/4: Notifying CoreIOT: UPDATING. Flashing ESP32-S3... "
                f"(current_fw={cur_fw}, wifi_status={wifi_state})"
            )
            self.mqtt_client.publish(TELEMETRY_TOPIC, json.dumps({"fw_state": "UPDATING"}), qos=1)

            espota_tool = self._find_espota_script()
            target_ip = self.esp32_ip or os.getenv("ESP32_IP")
            if not target_ip:
                raise RuntimeError("ESP32-S3 is not connected / Wi-Fi IP unavailable for OTA.")
            if not espota_tool:
                raise RuntimeError("espota.py tool not found; cannot flash ESP32-S3.")

            print(f"[CoreIOT OTA] Pushing binary over Wi-Fi via ArduinoOTA to {target_ip}:3232...")
            cmd = [sys.executable, espota_tool, "-i", target_ip, "-p", "3232", "-f", str(fw_file)]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
            if proc.returncode != 0:
                err_detail = (proc.stderr or proc.stdout or "").strip()
                raise RuntimeError(f"ArduinoOTA flash failed (exit code {proc.returncode}): {err_detail}")
            print("[CoreIOT OTA] Wireless ArduinoOTA flash succeeded!")

            time.sleep(3)
            prev_fw = cur_fw
            self.current_fw_title = fw_title
            self.current_fw_version = fw_version
            with self.telemetry_lock:
                self.latest_telemetry["fw_version"] = self.current_fw_version

            print("\n=======================================================")
            print("[CoreIOT Web OTA] Step 4/4: Firmware update SUCCESS!")
            print(f"Previous FW: {prev_fw} -> Updated to: {self.current_fw_title} {self.current_fw_version}")
            print("=======================================================\n")
            self.mqtt_client.publish(
                TELEMETRY_TOPIC,
                json.dumps({
                    "current_fw_title": self.current_fw_title,
                    "current_fw_version": self.current_fw_version,
                    "fw_state": "UPDATED",
                }),
                qos=1,
            )
            self.buffer_repo.insert_event(
                category="OTA",
                severity="INFO",
                message=f"Firmware update SUCCESS: {prev_fw} -> {fw_title} v{fw_version} on {target_ip}",
                meta={
                    "prev_fw": prev_fw,
                    "fw_title": fw_title,
                    "fw_version": fw_version,
                    "ip": target_ip,
                },
            )

        except Exception as e:
            cur_fw, wifi_state = self._get_device_fw_and_wifi_status()
            err_msg = f"{e} | current_fw={cur_fw} | wifi_status={wifi_state}"
            print(f"[CoreIOT OTA Failure] {err_msg}")
            try:
                self.mqtt_client.publish(
                    TELEMETRY_TOPIC,
                    json.dumps({
                        "fw_state": "FAILED",
                        "fw_error": str(e),
                        "current_fw_version": cur_fw,
                        "wifi_status": wifi_state,
                    }),
                    qos=1,
                )
            except Exception:
                pass
            self.buffer_repo.insert_event(
                category="OTA",
                severity="ERROR",
                message=(
                    f"OTA failed for {fw_title} v{fw_version} "
                    f"(current_fw={cur_fw}, wifi_status={wifi_state}): {e}"
                ),
                meta={
                    "fw_title": fw_title,
                    "fw_version": fw_version,
                    "current_fw": cur_fw,
                    "wifi_status": wifi_state,
                },
            )
        finally:
            self.ota_updating = False

    # --- Downstream Command Dispatcher ---
    def command_worker(self):
        """Worker thread dispatching queued commands over active transport to ESP32-S3."""
        while self.running:
            try:
                cmd = self.command_queue.get(timeout=1.0)
                sent = self.adapter.write_command(cmd)
                if not sent and self.transport != "ble":
                    if hasattr(self.adapter, "open") and self.adapter.open():
                        self.adapter.write_command(cmd)

                with self.telemetry_lock:
                    for k, v in cmd.items():
                        self.latest_telemetry[k] = v

                self.command_queue.task_done()
            except queue.Empty:
                continue
            except Exception as e:
                print(f"[Command Worker Error] {e}")

    # --- Store & Forward Synchronization Worker ---
    def _sync_once(self):
        """Execute a single Store-and-Forward synchronization cycle."""
        try:
            cloud_ok = False
            with self.telemetry_lock:
                cloud_ok = self.latest_telemetry["cloud_connected"]
                self.latest_telemetry["buffer_count"] = self.buffer_repo.count_unsynced()

            if cloud_ok:
                unsynced = self.buffer_repo.fetch_unsynced(limit=25)
                synced_ids = []
                for rec_id, payload_str in unsynced:
                    if self.use_gateway_api:
                        rec_data = json.loads(payload_str)
                        gw_dev = "YOLOUNO_MICROCLIMATE_01" if self.device_name == "Microclimate_Gateway" else self.device_name
                        gw_msg = {gw_dev: [{"ts": int(time.time() * 1000), "values": rec_data}]}
                        info = self.mqtt_client.publish(GATEWAY_TELEMETRY_TOPIC, json.dumps(gw_msg), qos=1)
                    else:
                        info = self.mqtt_client.publish(TELEMETRY_TOPIC, payload_str, qos=1)

                    if info.rc == mqtt.MQTT_ERR_SUCCESS:
                        synced_ids.append(rec_id)
                    else:
                        break

                if synced_ids:
                    self.buffer_repo.mark_synced(synced_ids)
                    print(f"[Buffer Sync] Synchronized {len(synced_ids)} buffered records to CoreIOT.")

                purged = self.buffer_repo.purge_synced(older_than_days=7.0)
                if purged > 0:
                    print(f"[Buffer Maintenance] Purged {purged} expired synced records from offline database.")

        except Exception as e:
            print(f"[Sync Worker Error] Synchronization error: {e}")

    def sync_worker(self):
        """Worker thread periodically syncing buffered SQLite records to CoreIOT Cloud."""
        while self.running:
            self._sync_once()
            time.sleep(3.0)

    # --- Web Local Monitor UI Providers ---
    def web_data_provider(self) -> Dict[str, Any]:
        with self.telemetry_lock:
            snap = dict(self.latest_telemetry)
            snap["buffer_count"] = self.buffer_repo.count_unsynced()
            return snap

    def web_command_consumer(self, cmd: Dict[str, Any]):
        print(f"\n[Web Monitor Control] Command dispatched from station UI: {cmd}")
        self.buffer_repo.insert_event(
            category="CONTROL",
            severity="INFO",
            message=f"Local SCADA command dispatched: {json.dumps(cmd)}",
            meta=cmd,
        )
        self.command_queue.put(cmd)

    def _dispatch_rpc_response(
        self, client, msg_topic: str, method: str, params: Any, target_dev: Optional[str], req_id: Any
    ):
        state = self.rpc_state(method)
        if state is not None:
            if msg_topic == GATEWAY_RPC_TOPIC and req_id is not None and target_dev:
                client.publish(GATEWAY_RPC_TOPIC, json.dumps({"device": target_dev, "id": req_id, "data": state}))
            elif req_id is not None:
                client.publish(f"v1/devices/me/rpc/response/{req_id}", json.dumps(state))
            return

        local_cmd = self.rpc_command(method, params)
        if "fan_speed" in local_cmd:
            self.buffer_repo.insert_event(
                category="CONTROL",
                severity="INFO",
                message=f"CoreIOT RPC command dispatched: {json.dumps(local_cmd)}",
                meta={"method": method, "command": local_cmd},
            )
            self.command_queue.put(local_cmd)

        if msg_topic == GATEWAY_RPC_TOPIC and req_id is not None and target_dev:
            client.publish(GATEWAY_RPC_TOPIC, json.dumps({"device": target_dev, "id": req_id, "data": {"success": True}}))
        elif req_id is not None:
            client.publish(f"v1/devices/me/rpc/response/{req_id}", json.dumps({"status": "SUCCESS", "applied": local_cmd}))

    def dispatch_hazard_log(self, payload: Dict[str, Any], force: bool = False) -> None:
        """Record microclimate/condensation hazard event to gateway log."""
        now_ts = time.time()
        if not force and (now_ts - self.last_alert_dispatch_ts < 20.0):
            return
        self.last_alert_dispatch_ts = now_ts

        t_val = float(payload.get("temperature", payload.get("temp", 0.0)) or 0.0)
        h_val = float(payload.get("humidity", payload.get("humi", 0.0)) or 0.0)
        dp_val = float(payload.get("dew_point", 0.0) or 0.0)
        sp_val = float(payload.get("dew_spread", 0.0) or 0.0)
        fan_val = int(payload.get("fan_speed", 0) or 0)
        risk_val = float(payload.get("tinyml_risk", 0.0) or 0.0)
        fw_val = str(payload.get("fw_version") or self.current_fw_version or "1.0.1")
        ts_str = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now_ts))

        record = (
            "======================================================================\n"
            "MICROCLIMATE & CONDENSATION HAZARD EVENT LOG\n"
            "======================================================================\n"
            f"Timestamp  : {ts_str}\n"
            f"Firmware   : {fw_val}\n"
            f"Temperature: {t_val:.2f} C\n"
            f"Humidity   : {h_val:.2f} %RH\n"
            f"Dew Point  : {dp_val:.2f} C\n"
            f"Dew Spread : {sp_val:.2f} C\n"
            f"Fan Speed  : {fan_val}%\n"
            f"TinyML Risk: {risk_val:.3f}\n"
            "======================================================================\n"
        )

        print(
            f"\n[Microclimate Hazard] FW={fw_val}, T={t_val:.1f}C, H={h_val:.1f}%, "
            f"Spread={sp_val:.1f}C, Fan={fan_val}%, Risk={risk_val:.3f}"
        )
        try:
            log_dir = PROJECT_ROOT.parent / "03_CoreIOT_Config"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_file = log_dir / "microclimate_hazard_log.txt"
            with open(log_file, "a", encoding="utf-8") as f:
                f.write(record + "\n")
        except Exception as err:
            print(f"[Hazard Log Warning] {err}")

    def _process_line(self, line: str) -> None:
        """Process a single incoming telemetry or log line from the hardware adapter."""
        if "[WiFi] Connected! IP:" in line:
            m_ip = re.search(r'\[WiFi\]\s*Connected!\s*IP:\s*([\d\.]+)', line)
            if m_ip:
                self.esp32_ip = m_ip.group(1).strip()
                with self.telemetry_lock:
                    self.latest_telemetry["ip"] = self.esp32_ip
                    self.latest_telemetry["wifi_connected"] = True
                    self.latest_telemetry["wifi_status"] = f"CONNECTED ({self.esp32_ip})"
                print(f"[CoreIOT OTA] Discovered ESP32-S3 Wi-Fi IP Address: {self.esp32_ip}")
        elif "[WiFi] Connect timeout" in line or "wifi_status" in line and "DISCONNECTED" in line:
            with self.telemetry_lock:
                self.latest_telemetry["wifi_connected"] = False
                if not self.esp32_ip:
                    self.latest_telemetry["wifi_status"] = "DISCONNECTED / NO_IP"

        payload = parse_uart_payload(line)
        if not payload:
            raw_tag = "BLE Raw Log" if self.transport == "ble" else "UART Raw Log"
            print(f"[{raw_tag}] {line}")
            return

        try:
            if payload.get("ip") and str(payload.get("ip")).lower() not in ("none", "", "0.0.0.0"):
                new_ip = str(payload.get("ip")).strip()
                if self.esp32_ip != new_ip:
                    self.esp32_ip = new_ip
                    print(f"[CoreIOT OTA] Discovered ESP32-S3 Wi-Fi IP Address from telemetry: {self.esp32_ip}")
                payload["wifi_status"] = f"CONNECTED ({new_ip})"
            elif payload.get("wifi_connected") is False or payload.get("wifi_status") == "DISCONNECTED":
                payload["wifi_status"] = "DISCONNECTED / NO_IP"
            else:
                _, cur_wifi = self._get_device_fw_and_wifi_status()
                payload.setdefault("wifi_status", cur_wifi)

            fw_ver = str(
                payload.get("fw_version")
                or payload.get("firmware")
                or self.current_fw_version
                or "1.0.1"
            )
            payload["fw_version"] = fw_ver

            t_val = float(payload.get("temperature", payload.get("temp", 27.0)) or 27.0)
            h_val = float(payload.get("humidity", payload.get("humi", 60.0)) or 60.0)
            sp_val = float(payload.get("dew_spread", 6.0) or 6.0)

            is_anom, anom_score = self.detector.update_and_predict(
                temperature=t_val,
                humidity=h_val,
                dew_spread=sp_val,
            )
            payload["is_anomaly"] = is_anom
            payload["anomaly_score"] = anom_score

            now_ts = time.time()
            sensor_alarm, alarm_changed = self.update_sensor_alarm_state(payload)

            with self.telemetry_lock:
                t_th = self.temp_threshold
                h_th = self.humidity_threshold

            payload["temp_threshold"] = t_th
            payload["humidity_threshold"] = h_th

            if sensor_alarm:
                payload["alarm_status"] = "MICROCLIMATE HAZARD"
                payload["alarm_notification"] = (
                    f"[HAZARD] FW={fw_ver}, T={t_val:.1f}C, H={h_val:.1f}%, DewSpread={sp_val:.1f}C, Fan={payload.get('fan_speed', 0)}%"
                )
                self.dispatch_hazard_log(payload, force=alarm_changed)
            elif h_val >= min(HUMIDITY_CLEAR_THRESHOLD, h_th - 5.0) or sp_val <= DEW_SPREAD_CLEAR_C:
                payload["alarm_status"] = "ELEVATED HUMIDITY"
                payload["alarm_notification"] = (
                    f"[WATCH] FW={fw_ver}, Humidity={h_val:.1f}%, DewSpread={sp_val:.1f}C. Fan={payload.get('fan_speed', 0)}%"
                )
            else:
                payload["alarm_status"] = "NORMAL (SAFE)"
                payload["alarm_notification"] = f"[SAFE] FW={fw_ver} microclimate within normal bounds."

            if alarm_changed:
                self.buffer_repo.insert_event(
                    category="ALARM",
                    severity="HAZARD" if sensor_alarm else "NORMAL",
                    message=payload.get("alarm_notification", "State changed"),
                    meta={"fw_version": fw_ver, "temp": t_val, "humi": h_val, "dew_spread": sp_val, "fan_speed": payload.get("fan_speed", 0)},
                )

            anom_int = 1 if int(is_anom) == 1 else 0
            if self._prev_anomaly_state is None or anom_int != self._prev_anomaly_state:
                anom_label = "ANOMALY" if anom_int == 1 else "NORMAL"
                prev_label = "INIT" if self._prev_anomaly_state is None else ("ANOMALY" if self._prev_anomaly_state == 1 else "NORMAL")
                self._prev_anomaly_state = anom_int
                if prev_label != "INIT":
                    self.buffer_repo.insert_event(
                        category="ANOMALY",
                        severity="WARN" if anom_int == 1 else "INFO",
                        message=f"Anomaly state changed [FW {fw_ver}]: {prev_label} -> {anom_label} (score={anom_score:.2f})",
                        meta={"fw_version": fw_ver, "is_anomaly": anom_int, "anomaly_score": anom_score, "temp": t_val, "humi": h_val},
                    )

            fan_spd = int(payload.get("fan_speed", 0) or 0)
            if self._last_logged_fan_speed is None or fan_spd != self._last_logged_fan_speed:
                prev_fan = self._last_logged_fan_speed
                self._last_logged_fan_speed = fan_spd
                if prev_fan is not None:
                    self.buffer_repo.insert_event(
                        category="FAN",
                        severity="INFO",
                        message=f"Fan speed changed [FW {fw_ver}]: {prev_fan}% -> {fan_spd}%",
                        meta={"fw_version": fw_ver, "prev_fan_speed": prev_fan, "fan_speed": fan_spd, "source": "telemetry"},
                    )

            with self.telemetry_lock:
                self.latest_telemetry.update(payload)
                self.latest_telemetry["last_seen"] = int(now_ts)
                cloud_ready = self.latest_telemetry["cloud_connected"]

            tinyml_risk = float(payload.get("tinyml_risk", 0.0) or 0.0)
            rx_tag = "BLE RX ESP32-S3" if self.transport == "ble" else "UART RX ESP32-S3"
            print(
                f"[{rx_tag}] FW: {fw_ver} | Temp: {t_val:.2f} C | Humi: {h_val:.2f}% | "
                f"DewPt: {payload.get('dew_point')} C | Spread: {sp_val:.2f} C | "
                f"Fan: {fan_spd}% | TinyML Risk: {tinyml_risk:.3f} | Anomaly: {is_anom}"
            )

            synced_flag = 0
            if cloud_ready:
                try:
                    if self.use_gateway_api:
                        gw_dev = "YOLOUNO_MICROCLIMATE_01" if self.device_name == "Microclimate_Gateway" else self.device_name
                        gw_msg = {gw_dev: [{"ts": int(now_ts * 1000), "values": payload}]}
                        info = self.mqtt_client.publish(GATEWAY_TELEMETRY_TOPIC, json.dumps(gw_msg), qos=1)
                    else:
                        info = self.mqtt_client.publish(TELEMETRY_TOPIC, json.dumps(payload), qos=1)
                    if info.rc == mqtt.MQTT_ERR_SUCCESS:
                        synced_flag = 1
                except Exception as pub_err:
                    print(f"[CoreIOT Publish Error] {pub_err}")
                    synced_flag = 0

            self.buffer_repo.insert(payload, synced=synced_flag)

        except Exception as parse_err:
            print(f"[Gateway Processing Error] {parse_err}")

    # --- Main Gateway Loop ---
    def run(self):
        self.running = True
        cur_fw, wifi_state = self._get_device_fw_and_wifi_status()

        print("=" * 65)
        print("STARTING LOCAL HARDWARE IOT GATEWAY (MICROCLIMATE)")
        if self.transport == "ble":
            print(f" -> Transport Mode       : Wireless BLE (Target: {getattr(self.adapter, 'target_name', BLE_DEFAULT_DEVICE_NAME)})")
        else:
            print(f" -> Serial Configuration : {getattr(self.adapter, 'port_name', None) or 'Auto-detect'} @ {getattr(self.adapter, 'baudrate', DEFAULT_BAUDRATE)}")
        print(f" -> Current FW / Wi-Fi   : {cur_fw} | {wifi_state}")
        print(f" -> OTA Startup Delay    : {self.ota_startup_delay_sec:.0f}s")
        print(f" -> CoreIOT Cloud Broker : {self.broker}:{BROKER_PORT}")
        print(f" -> Web Local Monitor UI : http://localhost:{self.web_monitor.port}")
        print("=" * 65)

        self.web_monitor.start(
            self.web_data_provider,
            self.web_command_consumer,
            events_provider=self.buffer_repo.fetch_events,
            ota_trigger_provider=self.trigger_manual_ota,
        )

        threading.Thread(target=self.command_worker, daemon=True).start()
        threading.Thread(target=self.sync_worker, daemon=True).start()

        try:
            self.mqtt_client.connect_async(self.broker, BROKER_PORT, keepalive=60)
            self.mqtt_client.loop_start()
        except Exception as e:
            print(f"[CoreIOT Warning] Failed to initialize MQTT client: {e}")

        self.adapter.open()

        src_label = "BLE wireless stream" if self.transport == "ble" else "UART data stream"
        print(f"[Gateway Core] Listening for {src_label} from ESP32-S3...")
        while self.running:
            try:
                line = self.adapter.read_line()
                if not line:
                    if self.transport != "ble" and hasattr(self.adapter, "ser"):
                        if not self.adapter.ser or not self.adapter.ser.is_open:
                            time.sleep(3.0)
                            self.adapter.open()
                        else:
                            time.sleep(0.05)
                    else:
                        time.sleep(0.05)
                    continue

                self._process_line(line)

            except KeyboardInterrupt:
                print("\n[Gateway] Shutting down Local Hardware Gateway...")
                break
            except Exception as e:
                print(f"[Gateway Error] {e}")
                time.sleep(1.0)

        self.running = False
        if self._ota_delay_timer is not None:
            self._ota_delay_timer.cancel()
        self.mqtt_client.loop_stop()
        self.web_monitor.stop()
        self.adapter.close()
        print("[Gateway] Shutdown complete.")


def main():
    parser = argparse.ArgumentParser(description="HCMUT Local Hardware IoT Gateway (ESP32-S3 Microclimate)")
    parser.add_argument("--transport", "-t", choices=["serial", "ble"], default="serial", help="Transport mode: serial (UART) or ble (Bluetooth Low Energy)")
    parser.add_argument("--ble", action="store_true", help="Shortcut to run with wireless BLE transport")
    parser.add_argument("--ble-name", default=BLE_DEFAULT_DEVICE_NAME, help="BLE advertising device name")
    parser.add_argument("--ble-mac", default=None, help="Target BLE MAC address (optional)")
    parser.add_argument("--port", "-p", default=None, help="Serial COM port (e.g., COM3 or /dev/ttyUSB0)")
    parser.add_argument("--baud", "-b", type=int, default=DEFAULT_BAUDRATE, help="Baudrate (default: 115200)")
    parser.add_argument("--web-port", "-w", type=int, default=WEB_PORT, help="Web Monitor UI port (default: 5050)")
    parser.add_argument("--broker", default=BROKER_ADDRESS, help="MQTT Broker host")
    parser.add_argument("--token", default=ACCESS_TOKEN, help="Device Access Token")
    parser.add_argument("--device-name", default=DEFAULT_DEVICE_NAME, help="Device/Gateway name in CoreIOT")
    parser.add_argument("--esp32-ip", default=None, help="ESP32-S3 Wi-Fi IP address for OTA")
    parser.add_argument("--ota-delay", type=float, default=DEFAULT_OTA_DELAY_SEC, help="Seconds to wait before running OTA after assignment (default: 60)")
    parser.add_argument("--device-api", action="store_true", help="Use Device API (v1/devices/me/telemetry)")
    parser.add_argument("--gateway-api", action="store_true", help="Send telemetry for child device using Gateway API")
    args = parser.parse_args()

    transport_mode = "ble" if args.ble else args.transport

    gw = LocalHardwareGateway(
        transport=transport_mode,
        serial_port=args.port,
        baudrate=args.baud,
        ble_name=args.ble_name,
        ble_mac=args.ble_mac,
        web_port=args.web_port,
        broker=args.broker,
        token=args.token,
        device_name=args.device_name,
        use_gateway_api=args.gateway_api and not args.device_api,
        esp32_ip=args.esp32_ip,
        ota_delay_sec=args.ota_delay,
    )
    gw.run()


if __name__ == "__main__":
    main()