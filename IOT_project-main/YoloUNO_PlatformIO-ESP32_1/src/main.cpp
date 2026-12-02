#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include "secrets.h"
#include "ota.h"
#include "rack_climate.h"
#include "rack_sensors_lcd.h"
#include "espnow_link.h"
#include "local_webserver.h"

#ifndef I2C_SDA_PIN
#define I2C_SDA_PIN 11
#endif

#ifndef I2C_SCL_PIN
#define I2C_SCL_PIN 12
#endif

#ifndef LCD_I2C_ADDR
#define LCD_I2C_ADDR 0x27
#endif

#ifndef FW_VERSION
#define FW_VERSION "0.0.0"
#endif

#ifndef COREIOT_OTA_PORT
#define COREIOT_OTA_PORT 1883
#endif

// Topics and payloads: docs/data_contract.md §3.
static const char *TOPIC_MAIN_TELEMETRY = "rack/rack01-main/telemetry";
static const char *TOPIC_MAIN_STATUS = "rack/rack01-main/status";
static const char *TOPIC_MAIN_CMD = "rack/rack01-main/cmd";
static const char *TOPIC_MAIN_ACK = "rack/rack01-main/cmd/ack";
static const char *TOPIC_ACT_TELEMETRY = "rack/rack01-act/telemetry";
static const char *TOPIC_ACT_STATUS = "rack/rack01-act/status";
static const char *TOPIC_ACT_CMD = "rack/rack01-act/cmd";
static const char *TOPIC_ACT_ACK = "rack/rack01-act/cmd/ack";
static const char *STATUS_ONLINE = "{\"online\":true}";
static const char *STATUS_OFFLINE = "{\"online\":false}";

typedef struct {
    bool valid;
    bool for_act;
    long id;
    char method[24];
    bool has_state;
    bool state;
} pending_cmd_t;

static WiFiClient s_wifi_client;
static PubSubClient s_mqtt_client(s_wifi_client);

static uint32_t s_last_poll_ms = 0;
static uint32_t s_last_mqtt_retry_ms = 0;
static rack_climate_t s_last_reading = {false, 0.0f, 0.0f};
static uint8_t s_relay_state = 0;
static int8_t s_act_online = -1;
static pending_cmd_t s_pending_cmd = {};

static const ota_config_t s_ota_config = {
    COREIOT_OTA_HOST, COREIOT_OTA_PORT, COREIOT_OTA_TOKEN, "rack01-main", FW_VERSION
};

static void ensureWifiConnected(void) {
    static bool started = false;
    static bool was_connected = false;
    static uint32_t last_try_ms = 0;
    static uint32_t last_log_ms = 0;
    uint32_t now = millis();

    if (WiFi.status() == WL_CONNECTED) {
        if (!was_connected) {
            was_connected = true;
            Serial.printf("[WiFi] Connected, IP: %s\n", WiFi.localIP().toString().c_str());
        }
        return;
    }

    if (was_connected) {
        was_connected = false;
        Serial.println("[WiFi] Lost connection");
    }

    // Start connecting once, then retry only after a long timeout.
    if (!started || (now - last_try_ms >= 20000)) {
        started = true;
        last_try_ms = now;
        Serial.printf("[WiFi] Connecting to %s...\n", WIFI_SSID);
        WiFi.disconnect();
        WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
        return;
    }

    if (now - last_log_ms >= 5000) {
        last_log_ms = now;
        Serial.printf("[WiFi] Waiting, status=%d\n", WiFi.status());
    }
}

static void publishCmdAck(const char *topic, long id, bool ok, const char *error) {
    JsonDocument doc;
    doc["id"] = id;
    doc["ok"] = ok;
    if (error) {
        doc["error"] = error;
    } else {
        doc["error"] = nullptr;
    }
    char payload[128];
    serializeJson(doc, payload, sizeof(payload));
    bool sent = s_mqtt_client.publish(topic, payload);
    Serial.printf("[MQTT] Ack (%s) %s: %s\n", sent ? "OK" : "FAIL", topic, payload);
}

static void onMqttMessage(char *topic, uint8_t *payload, unsigned int length) {
    bool for_act = (strcmp(topic, TOPIC_ACT_CMD) == 0);
    if (!for_act && strcmp(topic, TOPIC_MAIN_CMD) != 0) {
        return;
    }
    const char *ack_topic = for_act ? TOPIC_ACT_ACK : TOPIC_MAIN_ACK;

    JsonDocument doc;
    if (deserializeJson(doc, payload, length) || !doc["id"].is<long>() || !doc["method"].is<const char *>()) {
        Serial.println("[MQTT] Dropped malformed command");
        return;
    }
    long id = doc["id"].as<long>();
    if (s_pending_cmd.valid) {
        publishCmdAck(ack_topic, id, false, "busy");
        return;
    }

    s_pending_cmd.for_act = for_act;
    s_pending_cmd.id = id;
    strlcpy(s_pending_cmd.method, doc["method"].as<const char *>(), sizeof(s_pending_cmd.method));
    s_pending_cmd.has_state = doc["params"]["state"].is<bool>();
    s_pending_cmd.state = s_pending_cmd.has_state && doc["params"]["state"].as<bool>();
    s_pending_cmd.valid = true;
}

static void ensureMqttConnected(void) {
    if (WiFi.status() != WL_CONNECTED) {
        return;
    }
    if (s_mqtt_client.connected()) {
        return;
    }
    uint32_t now = millis();
    if (s_last_mqtt_retry_ms == 0 || (now - s_last_mqtt_retry_ms >= 5000)) {
        s_last_mqtt_retry_ms = now;
        String client_id = "rack01-main-" + String((uint32_t)ESP.getEfuseMac(), HEX);
        Serial.printf("[MQTT] Connecting to gateway %s:%d...\n", MQTT_BROKER_HOST, MQTT_BROKER_PORT);
        if (s_mqtt_client.connect(client_id.c_str(), MQTT_USERNAME, MQTT_PASSWORD,
                                  TOPIC_MAIN_STATUS, 1, true, STATUS_OFFLINE)) {
            Serial.println("[MQTT] Connected to gateway broker");
            s_mqtt_client.publish(TOPIC_MAIN_STATUS, STATUS_ONLINE, true);
            s_mqtt_client.subscribe(TOPIC_MAIN_CMD, 1);
            s_mqtt_client.subscribe(TOPIC_ACT_CMD, 1);
            s_act_online = -1;
        } else {
            Serial.printf("[MQTT] Connect failed, rc=%d\n", s_mqtt_client.state());
        }
    }
}

static void publishMainTelemetry(void) {
    if (!s_mqtt_client.connected() || !s_last_reading.ok) {
        return;
    }
    JsonDocument doc;
    doc["temperature"] = serialized(String(s_last_reading.temperature, 1));
    doc["humidity"] = serialized(String(s_last_reading.humidity, 1));
    doc["rssi"] = WiFi.RSSI();
    doc["fw_version"] = FW_VERSION;

    char payload[160];
    serializeJson(doc, payload, sizeof(payload));

    bool ok = s_mqtt_client.publish(TOPIC_MAIN_TELEMETRY, payload);
    Serial.printf("[MQTT] Publish (%s): %s\n", ok ? "OK" : "FAIL", payload);
}

static void publishActTelemetry(void) {
    if (!s_mqtt_client.connected()) {
        return;
    }
    JsonDocument doc;
    doc["relay_state"] = (s_relay_state != 0);

    char payload[64];
    serializeJson(doc, payload, sizeof(payload));
    s_mqtt_client.publish(TOPIC_ACT_TELEMETRY, payload);
}

static void setActOnline(bool online) {
    if (s_act_online == (online ? 1 : 0) || !s_mqtt_client.connected()) {
        return;
    }
    s_act_online = online ? 1 : 0;
    s_mqtt_client.publish(TOPIC_ACT_STATUS, online ? STATUS_ONLINE : STATUS_OFFLINE, true);
}

static void syncWebAndLcd(void) {
    uint32_t uptime = millis() / 1000;

    rack_web_status_t st;
    st.sensor_ok = s_last_reading.ok;
    st.temperature = s_last_reading.temperature;
    st.humidity = s_last_reading.humidity;
    st.relay_state = s_relay_state;
    st.uptime_sec = uptime;
    localWebserverUpdateStatus(&st);

    rackLcdUpdate(&s_last_reading, s_relay_state, uptime);
}

static bool onWebRelayCommand(uint8_t target_state, uint8_t *out_actual_state) {
    espnow_cmd_result_t res = mainEspnowSendRelayCmd(target_state, 2, 150);
    setActOnline(res.ack_received);
    if (res.ack_received) {
        s_relay_state = res.relay_state;
        if (out_actual_state) {
            *out_actual_state = s_relay_state;
        }
        syncWebAndLcd();
        publishActTelemetry();
        return true;
    }

#if defined(USE_MOCK_HARDWARE) && (USE_MOCK_HARDWARE == 1)
    s_relay_state = (target_state != 0) ? 1 : 0;
    if (out_actual_state) {
        *out_actual_state = s_relay_state;
    }
    syncWebAndLcd();
    publishActTelemetry();
    return true;
#else
    if (out_actual_state) {
        *out_actual_state = s_relay_state;
    }
    return false;
#endif
}

static void processPendingCmd(void) {
    if (!s_pending_cmd.valid) {
        return;
    }
    const char *ack_topic = s_pending_cmd.for_act ? TOPIC_ACT_ACK : TOPIC_MAIN_ACK;

    if (!s_pending_cmd.for_act || strcmp(s_pending_cmd.method, "setRelay") != 0) {
        publishCmdAck(ack_topic, s_pending_cmd.id, false, "unknown method");
    } else if (!s_pending_cmd.has_state) {
        publishCmdAck(ack_topic, s_pending_cmd.id, false, "params.state must be true or false");
    } else {
        bool ok = onWebRelayCommand(s_pending_cmd.state ? 1 : 0, nullptr);
        publishCmdAck(ack_topic, s_pending_cmd.id, ok, ok ? nullptr : "no ESP-NOW ack from rack01-act");
    }
    s_pending_cmd.valid = false;
}

void setup() {
    Serial.begin(115200);
    WiFi.mode(WIFI_STA);
    s_mqtt_client.setServer(MQTT_BROKER_HOST, MQTT_BROKER_PORT);
    s_mqtt_client.setCallback(onMqttMessage);

    rackSensorsLcdInit(I2C_SDA_PIN, I2C_SCL_PIN, LCD_I2C_ADDR);
    mainEspnowInit(DEFAULT_ESPNOW_CHANNEL);
    localWebserverInit(WEBUI_PORT, onWebRelayCommand);
    ota_begin(&s_ota_config);
    syncWebAndLcd();
}

void loop() {
    ensureWifiConnected();
    ensureMqttConnected();
    s_mqtt_client.loop();
    processPendingCmd();

    mainEspnowLoop();
    localWebserverLoop();

    uint32_t now = millis();
    if (now - s_last_poll_ms >= 3000) {
        s_last_poll_ms = now;
        rack_climate_t reading = rackSensorsReadClimate();
        if (reading.ok) {
            s_last_reading = reading;
            Serial.printf("[DHT20+LCD] temp=%.1f C, hum=%.1f %%RH, relay=%u\n",
                          s_last_reading.temperature, s_last_reading.humidity, s_relay_state);
            publishMainTelemetry();
            publishActTelemetry();
        } else {
            s_last_reading.ok = false;
            Serial.println("[DHT20+LCD] Failed to read real sensor");
        }
        syncWebAndLcd();
    }

    delay(10);
}
