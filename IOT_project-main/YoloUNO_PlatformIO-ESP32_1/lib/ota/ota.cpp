#include "ota.h"

#include <Arduino.h>
#include <ArduinoJson.h>
#include <Preferences.h>
#include <PubSubClient.h>
#include <Update.h>
#include "mbedtls/sha256.h"
#include <WiFi.h>

#define OTA_CHUNK_SIZE 4096
#define OTA_CHUNK_TIMEOUT_MS 10000
#define OTA_CHUNK_RETRIES 3
#define OTA_RECONNECT_MS 5000

static const char *TOPIC_TELEMETRY = "v1/devices/me/telemetry";
static const char *TOPIC_ATTR = "v1/devices/me/attributes";
static const char *TOPIC_ATTR_RESPONSE = "v1/devices/me/attributes/response/";
static const char *TOPIC_ATTR_REQUEST = "v1/devices/me/attributes/request/1";
static const char *TOPIC_FW_RESPONSE = "v2/fw/response/";
static const char *FW_KEYS = "fw_title,fw_version,fw_checksum,fw_checksum_algorithm,fw_size";

static String cfg_host;
static uint16_t cfg_port;
static String cfg_token;
static String cfg_title;
static String cfg_version;

static WiFiClient wifi_client;
static PubSubClient mqtt(wifi_client);
static Preferences prefs;

static bool downloading = false;
static uint32_t request_id = 0;
static uint32_t chunk_index = 0;
static uint32_t fw_size = 0;
static uint32_t received = 0;
static uint32_t last_request_ms = 0;
static uint8_t retries = 0;
static String target_version;
static String expected_sha256;
static mbedtls_sha256_context sha256_ctx;
static bool sha256_active = false;

static void sha256_start() {
  if (sha256_active) {
    mbedtls_sha256_free(&sha256_ctx);
  }
  mbedtls_sha256_init(&sha256_ctx);
  mbedtls_sha256_starts_ret(&sha256_ctx, 0);  // 0 = SHA-256 (not SHA-224)
  sha256_active = true;
}

static void sha256_release() {
  if (sha256_active) {
    mbedtls_sha256_free(&sha256_ctx);
    sha256_active = false;
  }
}

static void publish_json(JsonDocument &doc) {
  char buf[256];
  size_t len = serializeJson(doc, buf, sizeof(buf));
  mqtt.publish(TOPIC_TELEMETRY, (const uint8_t *)buf, len);
}

static void send_state(const char *state, const char *error = nullptr) {
  JsonDocument doc;
  doc["fw_state"] = state;
  if (error != nullptr) {
    doc["fw_error"] = error;
  }
  publish_json(doc);
  Serial.printf("[ota] %s %s\n", state, error != nullptr ? error : "");
}

static void report_current() {
  JsonDocument doc;
  doc["current_fw_title"] = cfg_title;
  doc["current_fw_version"] = cfg_version;
  publish_json(doc);
}

static void report_previous_update() {
  prefs.begin("ota", false);
  String pending = prefs.getString("pending", "");
  if (pending.length() > 0) {
    if (pending == cfg_version) {
      send_state("UPDATED");
    } else {
      String error = "booted " + cfg_version + ", expected " + pending;
      send_state("FAILED", error.c_str());
    }
    prefs.remove("pending");
  }
  prefs.end();
}

static void request_fw_attributes() {
  JsonDocument doc;
  doc["sharedKeys"] = FW_KEYS;
  char buf[160];
  size_t len = serializeJson(doc, buf, sizeof(buf));
  mqtt.publish(TOPIC_ATTR_REQUEST, (const uint8_t *)buf, len);
}

static void request_chunk() {
  char topic[64];
  snprintf(topic, sizeof(topic), "v2/fw/request/%lu/chunk/%lu",
           (unsigned long)request_id, (unsigned long)chunk_index);
  char size[8];
  snprintf(size, sizeof(size), "%d", OTA_CHUNK_SIZE);
  mqtt.publish(topic, size);
  last_request_ms = millis();
}

static void fail(const char *error) {
  Update.abort();
  sha256_release();
  downloading = false;
  send_state("FAILED", error);
}

static bool sha256_matches() {
  unsigned char hash[32];
  mbedtls_sha256_finish_ret(&sha256_ctx, hash);
  sha256_release();

  char hex[65];
  for (int i = 0; i < 32; i++) {
    snprintf(hex + i * 2, 3, "%02x", hash[i]);
  }
  hex[64] = '\0';
  return expected_sha256.equalsIgnoreCase(hex);
}

static void finish() {
  downloading = false;
  send_state("DOWNLOADED");
  if (!sha256_matches()) {
    Update.abort();
    send_state("FAILED", "SHA256 checksum mismatch");
    return;
  }
  if (!Update.end()) {
    send_state("FAILED", Update.errorString());
    return;
  }
  send_state("VERIFIED");
  send_state("UPDATING");
  prefs.begin("ota", false);
  prefs.putString("pending", target_version);
  prefs.end();
  for (int i = 0; i < 10; i++) {
    mqtt.loop();
    vTaskDelay(50);
  }
  ESP.restart();
}

static void start_update(JsonObjectConst attrs) {
  if (downloading) {
    return;
  }
  const char *title = attrs["fw_title"] | "";
  const char *version = attrs["fw_version"] | "";
  const char *checksum = attrs["fw_checksum"] | "";
  const char *algorithm = attrs["fw_checksum_algorithm"] | "";
  uint32_t size = attrs["fw_size"] | 0;

  if (strlen(title) == 0 || strlen(version) == 0) {
    return;
  }
  if (cfg_title != title) {
    Serial.printf("[ota] ignore package %s, this firmware is %s\n", title, cfg_title.c_str());
    return;
  }
  if (cfg_version == version) {
    return;
  }
  if (strcmp(algorithm, "SHA256") != 0) {
    send_state("FAILED", "only SHA256 checksum is supported");
    return;
  }
  if (strlen(checksum) != 64) {
    send_state("FAILED", "invalid SHA256 checksum");
    return;
  }
  if (size == 0 || !Update.begin(size)) {
    send_state("FAILED", size == 0 ? "fw_size is 0" : Update.errorString());
    return;
  }
  expected_sha256 = checksum;
  sha256_start();

  request_id++;
  chunk_index = 0;
  received = 0;
  retries = 0;
  fw_size = size;
  target_version = version;
  downloading = true;
  send_state("DOWNLOADING");
  request_chunk();
}

static void handle_chunk(const char *topic, const uint8_t *payload, unsigned int length) {
  unsigned long req = 0;
  unsigned long index = 0;
  if (!downloading || sscanf(topic, "v2/fw/response/%lu/chunk/%lu", &req, &index) != 2) {
    return;
  }
  if (req != request_id || index != chunk_index) {
    return;
  }
  if (length == 0) {
    if (received == fw_size) {
      finish();
    } else {
      fail("empty chunk before end of file");
    }
    return;
  }
  if (received + length > fw_size) {
    fail("received more bytes than fw_size");
    return;
  }
  if (Update.write((uint8_t *)payload, length) != length) {
    fail(Update.errorString());
    return;
  }
  mbedtls_sha256_update_ret(&sha256_ctx, payload, length);
  received += length;
  chunk_index++;
  retries = 0;
  if (received == fw_size) {
    finish();
  } else {
    request_chunk();
  }
}

static void on_message(char *topic, uint8_t *payload, unsigned int length) {
  if (strncmp(topic, TOPIC_FW_RESPONSE, strlen(TOPIC_FW_RESPONSE)) == 0) {
    handle_chunk(topic, payload, length);
    return;
  }
  JsonDocument doc;
  if (deserializeJson(doc, payload, length)) {
    return;
  }
  if (strncmp(topic, TOPIC_ATTR_RESPONSE, strlen(TOPIC_ATTR_RESPONSE)) == 0) {
    start_update(doc["shared"].as<JsonObjectConst>());
  } else if (strcmp(topic, TOPIC_ATTR) == 0 && doc["fw_version"].is<const char *>()) {
    // Pushed updates may hold only the changed keys, so ask for the full set.
    request_fw_attributes();
  }
}

static bool ota_connect() {
  String client_id = "ota-" + WiFi.macAddress();
  if (!mqtt.connect(client_id.c_str(), cfg_token.c_str(), nullptr)) {
    Serial.printf("[ota] CoreIOT connect failed, state %d\n", mqtt.state());
    return false;
  }
  mqtt.subscribe(TOPIC_ATTR);
  mqtt.subscribe("v1/devices/me/attributes/response/+");
  mqtt.subscribe("v2/fw/response/+/chunk/+");
  report_current();
  report_previous_update();
  if (downloading) {
    request_chunk();
  } else {
    request_fw_attributes();
  }
  return true;
}

static void ota_task(void *pvParameters) {
  while (1) {
    if (WiFi.status() != WL_CONNECTED) {
      vTaskDelay(1000);
      continue;
    }
    if (!mqtt.connected() && !ota_connect()) {
      vTaskDelay(OTA_RECONNECT_MS);
      continue;
    }
    mqtt.loop();
    if (downloading && millis() - last_request_ms > OTA_CHUNK_TIMEOUT_MS) {
      if (++retries > OTA_CHUNK_RETRIES) {
        fail("chunk timeout");
      } else {
        request_chunk();
      }
    }
    vTaskDelay(10);
  }
}

void ota_begin(const ota_config_t *config) {
  cfg_host = config->host;
  cfg_port = config->port;
  cfg_token = config->token;
  cfg_title = config->fw_title;
  cfg_version = config->fw_version;
  mqtt.setServer(cfg_host.c_str(), cfg_port);
  mqtt.setBufferSize(OTA_CHUNK_SIZE + 128);
  mqtt.setCallback(on_message);
  xTaskCreate(ota_task, "OTA", 8192, NULL, 1, NULL);
}