#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include "secrets.h"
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

static WiFiClient s_wifi_client;
static PubSubClient s_mqtt_client(s_wifi_client);

static uint32_t s_last_poll_ms = 0;
static uint32_t s_last_mqtt_retry_ms = 0;
static rack_climate_t s_last_reading = {false, 0.0f, 0.0f};
static uint8_t s_relay_state = 0;

static void ensureWifiConnected(void) {
    if (WiFi.status() == WL_CONNECTED) {
        return;
    }
    static uint32_t last_wifi_ms = 0;
    uint32_t now = millis();
    if (last_wifi_ms == 0 || (now - last_wifi_ms >= 5000)) {
        last_wifi_ms = now;
        Serial.printf("[WiFi] Connecting to %s...\n", WIFI_SSID);
        WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    }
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
        Serial.printf("[CoreIOT] Connecting MQTT %s:%d...\n", COREIOT_SERVER, COREIOT_PORT);
        if (s_mqtt_client.connect(client_id.c_str(), COREIOT_ACCESS_TOKEN, nullptr)) {
            Serial.println("[CoreIOT] MQTT connected!");
        } else {
            Serial.printf("[CoreIOT] MQTT connect failed, rc=%d\n", s_mqtt_client.state());
        }
    }
}

static void publishCoreIotTelemetry(void) {
    if (!s_mqtt_client.connected() || !s_last_reading.ok) {
        return;
    }
    JsonDocument doc;
    doc["temperature"] = s_last_reading.temperature;
    doc["humidity"] = s_last_reading.humidity;
    doc["relay_state"] = s_relay_state;
    doc["uptime_sec"] = millis() / 1000;

    char payload[160];
    serializeJson(doc, payload, sizeof(payload));

    bool ok = s_mqtt_client.publish("v1/devices/me/telemetry", payload);
    Serial.printf("[CoreIOT] Publish (%s): %s\n", ok ? "OK" : "FAIL", payload);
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
    if (res.ack_received) {
        s_relay_state = res.relay_state;
        if (out_actual_state) {
            *out_actual_state = s_relay_state;
        }
        syncWebAndLcd();
        publishCoreIotTelemetry();
        return true;
    }

#if defined(USE_MOCK_HARDWARE) && (USE_MOCK_HARDWARE == 1)
    s_relay_state = (target_state != 0) ? 1 : 0;
    if (out_actual_state) {
        *out_actual_state = s_relay_state;
    }
    syncWebAndLcd();
    publishCoreIotTelemetry();
    return true;
#else
    if (out_actual_state) {
        *out_actual_state = s_relay_state;
    }
    return false;
#endif
}

void setup() {
    Serial.begin(115200);
    WiFi.mode(WIFI_STA);
    s_mqtt_client.setServer(COREIOT_SERVER, COREIOT_PORT);

    rackSensorsLcdInit(I2C_SDA_PIN, I2C_SCL_PIN, LCD_I2C_ADDR);
    mainEspnowInit(DEFAULT_ESPNOW_CHANNEL);
    localWebserverInit(WEBUI_PORT, onWebRelayCommand);
    syncWebAndLcd();
}

void loop() {
    ensureWifiConnected();
    ensureMqttConnected();
    s_mqtt_client.loop();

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
            publishCoreIotTelemetry();
        } else {
            s_last_reading.ok = false;
            Serial.println("[DHT20+LCD] Failed to read real sensor");
        }
        syncWebAndLcd();
    }

    delay(10);
}