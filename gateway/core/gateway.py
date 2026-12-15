"""
LocalHardwareGateway: ties together the UART link, offline buffer, AI detector,
CoreIOT MQTT (telemetry / RPC / OTA) and the local web monitor.
"""

import json
import queue
import threading
import time
from typing import Any, Dict, Optional, Tuple

import paho.mqtt.client as mqtt

from ..ai.isolation_detector import IsolationDetector
from ..alarm.hazard_log import AlarmMixin
from ..cloud.mqtt_client import MqttMixin
from ..cloud.ota_manager import OtaMixin
from ..cloud.rpc_handler import RpcMixin
from .telemetry_pipeline import TelemetryPipelineMixin
from ..config import (
    ACCESS_TOKEN,
    BROKER_ADDRESS,
    BROKER_PORT,
    DATA_DIR,
    DEFAULT_BAUDRATE,
    DEFAULT_DEVICE_NAME,
    DEFAULT_OTA_DELAY_SEC,
    GATEWAY_TELEMETRY_TOPIC,
    HUMIDITY_ALARM_THRESHOLD,
    TELEMETRY_TOPIC,
    TEMP_ALARM_THRESHOLD_C,
    WEB_PORT,
)
from ..storage.offline_buffer import OfflineBufferRepository
from ..transport.serial_adapter import HardwareSerialAdapter
from ..web.server import EmbeddedWebMonitor


class LocalHardwareGateway(TelemetryPipelineMixin, MqttMixin, RpcMixin, OtaMixin, AlarmMixin):
    def __init__(
        self,
        serial_port: Optional[str] = None,
        baudrate: int = DEFAULT_BAUDRATE,
        web_port: int = WEB_PORT,
        broker: str = BROKER_ADDRESS,
        token: str = ACCESS_TOKEN,
        device_name: str = DEFAULT_DEVICE_NAME,
        use_gateway_api: bool = False,
        esp32_ip: Optional[str] = None,
        ota_delay_sec: float = DEFAULT_OTA_DELAY_SEC,
    ):
        # 1. Offline storage repository (SQLite WAL)
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self.db_path = DATA_DIR / "gateway_hardware_buffer.db"
        self.buffer_repo = OfflineBufferRepository(self.db_path)

        # 2. Transport Adapter (USB UART)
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

        gw_label = "Hardware (UART ESP32-S3)"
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

    # --- Downstream Command Dispatcher ---
    def command_worker(self):
        """Worker thread dispatching queued commands over active transport to ESP32-S3."""
        while self.running:
            try:
                cmd = self.command_queue.get(timeout=1.0)
                sent = self.adapter.write_command(cmd)
                if not sent:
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

    # --- Main Gateway Loop ---
    def run(self):
        self.running = True
        cur_fw, wifi_state = self._get_device_fw_and_wifi_status()

        print("=" * 65)
        print("STARTING LOCAL HARDWARE IOT GATEWAY (MICROCLIMATE)")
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

        src_label = "UART data stream"
        print(f"[Gateway Core] Listening for {src_label} from ESP32-S3...")
        while self.running:
            try:
                line = self.adapter.read_line()
                if not line:
                    if hasattr(self.adapter, "ser"):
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
