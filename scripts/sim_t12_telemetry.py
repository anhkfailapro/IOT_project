import json
import time
import paho.mqtt.client as mqtt

BROKER_HOST = "app.coreiot.io"  # Đổi nếu broker của tài khoản khác
BROKER_PORT = 1883
ACCESS_TOKEN = "bgiZ3rCRrP0r0TYqBGB7"  # Điền Access Token của rack01-main-sim khi chạy

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.username_pw_set(ACCESS_TOKEN, "")
client.connect(BROKER_HOST, BROKER_PORT, keepalive=60)
client.loop_start()

# 1. Gói bình thường (dưới ngưỡng temp_high=35, hum_high=75)
normal_msg = {
    "ts": int(time.time() * 1000),
    "temperature": 26.5,
    "humidity": 58.0,
}
client.publish("v1/devices/me/telemetry", json.dumps(normal_msg), qos=1)
print("Sent normal:", normal_msg)
time.sleep(3)

# 2. Gói vượt ngưỡng -> kích hoạt Script Filter -> Create Alarm (RACK_MICROCLIMATE_ANOMALY)
high_msg = {
    "ts": int(time.time() * 1000),
    "temperature": 42.0,
    "humidity": 82.0,
}
client.publish("v1/devices/me/telemetry", json.dumps(high_msg), qos=1)
print("Sent high:", high_msg)
time.sleep(2)

client.loop_stop()
client.disconnect()

