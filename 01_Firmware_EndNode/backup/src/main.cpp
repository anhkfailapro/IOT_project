// BACKUP COPY of 01_Firmware_EndNode/src/main.cpp (2026-12-07).
// This file is NOT compiled: PlatformIO builds only 01_Firmware_EndNode/src/.
// The active src/main.cpp still contains all of this code, unchanged.
// Later, when a feature is removed from src/main.cpp, copy the block back from here
// to the place named in its comment. See docs PROJECT_SUMMARY.md section 4.4.

// =====================================================================
// [B-01] BLE (NimBLE) - not a registered technology code
// =====================================================================

// --- top of file, with the other #include lines ---
#include <NimBLEDevice.h>

// --- section 'BLE UUIDS' (after OTA_HOSTNAME) ---
// ==================== BLE UUIDS ====================
static constexpr const char* BLE_DEVICE_NAME = "YoloUNO_Microclimate";
static constexpr const char* SERVICE_UUID = "6E400001-B5A3-F393-E0A9-E50E24DCCA9E";
static constexpr const char* CHAR_TELEMETRY_UUID = "6E400003-B5A3-F393-E0A9-E50E24DCCA9E";
static constexpr const char* CHAR_COMMAND_UUID = "1c95d5e3-d8f7-413a-bf3d-7a2e5d7be87e";

// --- section 'HARDWARE OBJECTS' (after the lcd object) ---
NimBLEServer* bleServer = nullptr;
NimBLECharacteristic* telemetryChar = nullptr;
bool bleClientConnected = false;

// --- end of publishTelemetry(), after Serial.println(jsonBuf); ---
  if (bleClientConnected && telemetryChar != nullptr) {
    telemetryChar->setValue(reinterpret_cast<uint8_t*>(jsonBuf), strlen(jsonBuf));
    telemetryChar->notify();
  }

// --- after processSerialCommands() ---
// ==================== BLE CALLBACKS (NimBLE v2.x) ====================
class ServerCallbacks : public NimBLEServerCallbacks {
  void onConnect(NimBLEServer* pServer, NimBLEConnInfo& connInfo) override {
    bleClientConnected = true;
    Serial.println("[BLE] Client connected");
  }

  void onDisconnect(NimBLEServer* pServer, NimBLEConnInfo& connInfo, int reason) override {
    bleClientConnected = false;
    Serial.printf("[BLE] Client disconnected (reason=%d) -> restarting advertising\n", reason);
    NimBLEDevice::startAdvertising();
  }
};

class CommandCallbacks : public NimBLECharacteristicCallbacks {
  void onWrite(NimBLECharacteristic* pCharacteristic, NimBLEConnInfo& connInfo) override {
    NimBLEAttValue rxValue = pCharacteristic->getValue();
    if (rxValue.size() > 0) {
      String cmd(reinterpret_cast<const char*>(rxValue.data()), rxValue.size());
      Serial.printf("[BLE RX Command] %s\n", cmd.c_str());
      handleCommand(cmd);
    }
  }
};

void initBle() {
  NimBLEDevice::init(BLE_DEVICE_NAME);
  bleServer = NimBLEDevice::createServer();
  bleServer->setCallbacks(new ServerCallbacks());

  NimBLEService* service = bleServer->createService(SERVICE_UUID);
  telemetryChar = service->createCharacteristic(
      CHAR_TELEMETRY_UUID,
      NIMBLE_PROPERTY::READ | NIMBLE_PROPERTY::NOTIFY);

  NimBLECharacteristic* commandChar = service->createCharacteristic(
      CHAR_COMMAND_UUID,
      NIMBLE_PROPERTY::WRITE | NIMBLE_PROPERTY::WRITE_NR);
  commandChar->setCallbacks(new CommandCallbacks());

  NimBLEAdvertising* advertising = NimBLEDevice::getAdvertising();
  advertising->addServiceUUID(SERVICE_UUID);
  advertising->enableScanResponse(true);
  advertising->start();
  Serial.printf("[BLE] Advertising as %s\n", BLE_DEVICE_NAME);
}

// --- in setup(), after applyFanHardwareOutput(0); ---
  initBle();

// =====================================================================
// [B-02] WiFi + ArduinoOTA - T14 not complete (WiFi is used only for OTA)
// =====================================================================

// --- top of file, with the other #include lines ---
#include <WiFi.h>
#include <ArduinoOTA.h>

// --- section 'TIMING & CONTROL CONSTANTS' ---
// Avoid colliding with build-flag macros (-DWIFI_SSID / -DWIFI_PASSWORD)
#ifndef WIFI_SSID
#define WIFI_SSID ""
#endif

#ifndef WIFI_PASSWORD
#define WIFI_PASSWORD ""
#endif

constexpr const char* OTA_HOSTNAME = "yolouno-microclimate";

// --- after initBle() ---
void initWifiAndOta() {
  if (strlen(WIFI_SSID) == 0) {
    Serial.println("[WiFi] SSID empty, skipping WiFi/OTA");
    return;
  }

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  uint32_t startMs = millis();
  while (WiFi.status() != WL_CONNECTED && (millis() - startMs) < 8000) {
    delay(250);
  }

  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("[WiFi] Connected, IP: %s\n", WiFi.localIP().toString().c_str());
    ArduinoOTA.setHostname(OTA_HOSTNAME);
    ArduinoOTA.begin();
    Serial.println("[OTA] Ready");
  } else {
    Serial.println("[WiFi] Connect timeout, continuing offline");
  }
}

// --- in setup(), after initBle(); ---
  initWifiAndOta();

// --- in loop(), after processSerialCommands(); ---
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("[WiFi] Connected, IP: %s\n", WiFi.localIP().toString().c_str());
    ArduinoOTA.setHostname(OTA_HOSTNAME);
    ArduinoOTA.begin();
    Serial.println("[OTA] Ready");
  } else {
    Serial.println("[WiFi] Connect timeout, continuing offline");
  }
