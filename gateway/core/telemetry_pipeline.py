"""Per-line processing: parse -> anomaly score -> alarm state -> cloud publish -> buffer."""

import json
import re
import time

import paho.mqtt.client as mqtt

from ..config import (
    DEW_SPREAD_CLEAR_C,
    GATEWAY_TELEMETRY_TOPIC,
    HUMIDITY_CLEAR_THRESHOLD,
    TELEMETRY_TOPIC,
)
from ..transport.uart_parser import parse_uart_payload


class TelemetryPipelineMixin:
    """Processing of each telemetry line from the node (used by LocalHardwareGateway)."""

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
            raw_tag = "UART Raw Log"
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
            rx_tag = "UART RX ESP32-S3"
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
