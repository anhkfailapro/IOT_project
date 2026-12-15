"""MQTT callbacks and threshold publishing for the CoreIOT connection."""

import json
from typing import Any, Optional

from ..config import (
    GATEWAY_RPC_TOPIC,
    RPC_REQUEST_TOPIC,
    TELEMETRY_TOPIC,
)


class MqttMixin:
    """CoreIOT MQTT connection callbacks (used by LocalHardwareGateway)."""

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
