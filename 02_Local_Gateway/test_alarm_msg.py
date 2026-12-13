import json
import time
import paho.mqtt.client as mqtt

BROKER_ADDRESS = "app.coreiot.io"
BROKER_PORT = 1883
ACCESS_TOKEN = "I8m6HgjoiBRjLZ7wBt6A"
TOPIC = "v1/devices/me/telemetry"

payload = {
    "temp": 36.5,
    "humi": 89.0,
    "dew_spread": 1.6,
}

if hasattr(mqtt, "CallbackAPIVersion"):
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
else:
    client = mqtt.Client()

client.username_pw_set(ACCESS_TOKEN)
client.connect(BROKER_ADDRESS, BROKER_PORT, keepalive=60)
client.publish(TOPIC, json.dumps(payload), qos=1)
time.sleep(1)
client.disconnect()
print("Da gui toi BTL_IOT:", payload)