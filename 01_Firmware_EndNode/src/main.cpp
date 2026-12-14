#include <Arduino.h>
#include "tinyml_microclimate_model.h"
#include <Wire.h>
#include <DHT20.h>
#include <LiquidCrystal_I2C.h>
#include <NimBLEDevice.h>
#include <WiFi.h>
#include <ArduinoOTA.h>
#include <cmath>
#include <cstring>

// ==================== FIRMWARE & PIN CONFIGURATION ====================
constexpr const char* APP_FIRMWARE_VERSION = FIRMWARE_VERSION;

// Keep I2C strictly for LCD (0x21) and DHT20 (0x38).
// Fan PWM is isolated on D3 (GPIO6) to avoid I2C bus lockups.
constexpr int I2C_SDA_PIN = 11;
constexpr int I2C_SCL_PIN = 12;
constexpr uint32_t I2C_CLOCK_HZ = 100000;

constexpr uint8_t LCD_I2C_ADDR = 0x21;
constexpr uint8_t LCD_COLS = 16;
constexpr uint8_t LCD_ROWS = 2;

constexpr int FAN_PWM_PIN = 6;        // D3 on YoloUNO ESP32-S3
constexpr int FAN_PWM_CHANNEL = 0;
constexpr int FAN_PWM_FREQ_HZ = 25000;
constexpr int FAN_PWM_RES_BITS = 8;

// ==================== TIMING & CONTROL CONSTANTS ====================
constexpr uint32_t TELEMETRY_INTERVAL_MS = 2000;
constexpr uint32_t MANUAL_OVERRIDE_DURATION_MS = 60000; // 60s override before returning to AUTO

constexpr const char* OTA_HOSTNAME = "yolouno-microclimate";

// ==================== BLE UUIDS ====================
static constexpr const char* BLE_DEVICE_NAME = "YoloUNO_Microclimate";
static constexpr const char* SERVICE_UUID = "6E400001-B5A3-F393-E0A9-E50E24DCCA9E";
static constexpr const char* CHAR_TELEMETRY_UUID = "6E400003-B5A3-F393-E0A9-E50E24DCCA9E";
static constexpr const char* CHAR_COMMAND_UUID = "1c95d5e3-d8f7-413a-bf3d-7a2e5d7be87e";

// ==================== HARDWARE OBJECTS ====================
DHT20 dht20;
LiquidCrystal_I2C lcd(LCD_I2C_ADDR, LCD_COLS, LCD_ROWS);

NimBLEServer* bleServer = nullptr;
NimBLECharacteristic* telemetryChar = nullptr;
bool bleClientConnected = false;

// ==================== SYSTEM STATE ====================
float currentTempC = 25.0f;
float currentHumiPct = 60.0f;
float currentDewPointC = 16.6f;
float currentDewSpreadC = 8.4f;
float currentTinyMlRisk = 0.15f;
bool alertActive = false;

int currentFanSpeedPct = 0;
bool manualFanOverride = false;
uint32_t manualOverrideUntilMs = 0;

bool wifiConnectedState = false;
String wifiStatusStr = "DISCONNECTED / NO_IP";
String wifiIpStr = "none";

uint32_t lastTelemetryMs = 0;
String serialLineBuffer;

// ==================== HELPER FUNCTIONS ====================
void refreshWifiStatus() {
  if (WiFi.status() == WL_CONNECTED) {
    IPAddress ip = WiFi.localIP();
    wifiIpStr = ip.toString();
    if (wifiIpStr != "0.0.0.0" && wifiIpStr.length() > 0) {
      wifiConnectedState = true;
      wifiStatusStr = "CONNECTED (" + wifiIpStr + ")";
      return;
    }
    wifiConnectedState = true;
    wifiStatusStr = "CONNECTED (NO_IP)";
    return;
  }

  wifiConnectedState = false;
  wifiIpStr = "none";
  wifiStatusStr = "DISCONNECTED / NO_IP";
}

float computeDewPointC(float tempC, float humiPct) {
  if (isnan(tempC) || isnan(humiPct) || humiPct <= 1.0f) {
    return tempC;
  }
  const float a = 17.625f;
  const float b = 243.04f;
  float gamma = (a * tempC) / (b + tempC) + logf(humiPct / 100.0f);
  return (b * gamma) / (a - gamma);
}

float computeMicroclimateRisk(float tempC, float humiPct, float dewSpreadC) {
  float tempScore = (tempC - 26.0f) / 14.0f;
  if (tempScore < 0.0f) tempScore = 0.0f;
  if (tempScore > 1.0f) tempScore = 1.0f;

  float humiScore = (humiPct - 50.0f) / 45.0f;
  if (humiScore < 0.0f) humiScore = 0.0f;
  if (humiScore > 1.0f) humiScore = 1.0f;

  float dewScore = 0.0f;
  if (dewSpreadC <= 5.0f) {
    dewScore = (5.0f - dewSpreadC) / 5.0f;
    if (dewScore > 1.0f) dewScore = 1.0f;
  }

  float risk = 0.40f * tempScore + 0.25f * humiScore + 0.35f * dewScore;
  if (risk < 0.0f) return 0.0f;
  if (risk > 1.0f) return 1.0f;
  return risk;
}

int clampFanSpeed(int speed) {
  if (speed < 0) return 0;
  if (speed > 100) return 100;
  return speed;
}

void initFanPwm() {
#if defined(ESP_ARDUINO_VERSION_MAJOR) && (ESP_ARDUINO_VERSION_MAJOR >= 3)
  ledcAttach(FAN_PWM_PIN, FAN_PWM_FREQ_HZ, FAN_PWM_RES_BITS);
#else
  ledcSetup(FAN_PWM_CHANNEL, FAN_PWM_FREQ_HZ, FAN_PWM_RES_BITS);
  ledcAttachPin(FAN_PWM_PIN, FAN_PWM_CHANNEL);
#endif
}

void applyFanHardwareOutput(int speedPct) {
  currentFanSpeedPct = clampFanSpeed(speedPct);
  uint32_t maxDuty = (1U << FAN_PWM_RES_BITS) - 1U;
  uint32_t duty = (static_cast<uint32_t>(currentFanSpeedPct) * maxDuty) / 100U;

#if defined(ESP_ARDUINO_VERSION_MAJOR) && (ESP_ARDUINO_VERSION_MAJOR >= 3)
  ledcWrite(FAN_PWM_PIN, duty);
#else
  ledcWrite(FAN_PWM_CHANNEL, duty);
#endif
}

void setManualFanSpeed(int speedPct, uint32_t durationMs = MANUAL_OVERRIDE_DURATION_MS) {
  manualFanOverride = true;
  manualOverrideUntilMs = millis() + durationMs;
  applyFanHardwareOutput(speedPct);
  Serial.printf("[ACK] Fan (GPIO %d) set to %d%% (manual for %lus)\n",
                FAN_PWM_PIN,
                currentFanSpeedPct,
                static_cast<unsigned long>(durationMs / 1000UL));
}

void setAutoFanMode() {
  manualFanOverride = false;
  manualOverrideUntilMs = 0;
  Serial.printf("[ACK] Fan (GPIO %d) mode set to AUTO\n", FAN_PWM_PIN);
}

void updateAutoFanControl(float tempC, float dewSpreadC, float risk) {
  if (manualFanOverride) {
    if (static_cast<int32_t>(millis() - manualOverrideUntilMs) >= 0) {
      manualFanOverride = false;
      Serial.println("[INFO] Manual override expired -> returning to AUTO");
    } else {
      applyFanHardwareOutput(currentFanSpeedPct);
      return;
    }
  }

  if (!alertActive) {
    if (tempC >= 33.0f || dewSpreadC <= 2.5f || risk >= 0.70f) {
      alertActive = true;
    }
  } else {
    if (tempC <= 32.0f && dewSpreadC >= 3.5f && risk < 0.50f) {
      alertActive = false;
    }
  }

  int targetSpeed = 0;
  if (alertActive) {
    targetSpeed = 100;
  } else if (tempC >= 30.0f || risk >= 0.45f) {
    targetSpeed = 50;
  } else {
    targetSpeed = 0;
  }

  applyFanHardwareOutput(targetSpeed);
}

void scanI2cBus() {
  Serial.print("[I2C] Scan:");
  for (uint8_t addr = 1; addr < 127; addr++) {
    Wire.beginTransmission(addr);
    if (Wire.endTransmission() == 0) {
      Serial.printf(" 0x%02X", addr);
    }
  }
  Serial.println();
}

void updateLcdDisplay() {
  char line0[17];
  char line1[17];

  snprintf(line0, sizeof(line0), "T:%4.1fC H:%4.1f%%", currentTempC, currentHumiPct);
  snprintf(line1, sizeof(line1), "F:%3d%% %s R:%.2f",
           currentFanSpeedPct,
           manualFanOverride ? "MAN" : "AUT",
           currentTinyMlRisk);

  lcd.setCursor(0, 0);
  lcd.print("                ");
  lcd.setCursor(0, 0);
  lcd.print(line0);

  lcd.setCursor(0, 1);
  lcd.print("                ");
  lcd.setCursor(0, 1);
  lcd.print(line1);
}

bool extractIntField(const String& payload, const char* key, int& outVal) {
  String pattern = String("\"") + key + "\"";
  int keyPos = payload.indexOf(pattern);
  if (keyPos < 0) return false;

  int colonPos = payload.indexOf(':', keyPos + pattern.length());
  if (colonPos < 0) return false;

  int idx = colonPos + 1;
  while (idx < static_cast<int>(payload.length()) &&
         (payload[idx] == ' ' || payload[idx] == '\t' || payload[idx] == '"')) {
    idx++;
  }

  String numStr;
  if (idx < static_cast<int>(payload.length()) && (payload[idx] == '-' || payload[idx] == '+')) {
    numStr += payload[idx++];
  }
  while (idx < static_cast<int>(payload.length()) && isDigit(payload[idx])) {
    numStr += payload[idx++];
  }

  if (numStr.length() == 0) return false;
  outVal = numStr.toInt();
  return true;
}

bool extractStringField(const String& payload, const char* key, String& outVal) {
  String pattern = String("\"") + key + "\"";
  int keyPos = payload.indexOf(pattern);
  if (keyPos < 0) return false;

  int colonPos = payload.indexOf(':', keyPos + pattern.length());
  if (colonPos < 0) return false;

  int firstQuote = payload.indexOf('"', colonPos + 1);
  if (firstQuote < 0) return false;

  int secondQuote = payload.indexOf('"', firstQuote + 1);
  if (secondQuote < 0) return false;

  outVal = payload.substring(firstQuote + 1, secondQuote);
  outVal.trim();
  outVal.toLowerCase();
  return true;
}

void handleCommand(const String& rawCmd) {
  String cmd = rawCmd;
  cmd.trim();
  if (cmd.length() == 0) return;

  String lowerCmd = cmd;
  lowerCmd.toLowerCase();

  if (lowerCmd.indexOf("ota") >= 0 || lowerCmd.indexOf("fw_update") >= 0) {
    refreshWifiStatus();
    Serial.printf("[OTA CHECK] FW=%s | wifi_status=%s | ip=%s\n",
                  APP_FIRMWARE_VERSION, wifiStatusStr.c_str(), wifiIpStr.c_str());
    return;
  }

  if (lowerCmd == "auto" || lowerCmd == "mode:auto") {
    setAutoFanMode();
    updateAutoFanControl(currentTempC, currentDewSpreadC, currentTinyMlRisk);
    updateLcdDisplay();
    return;
  }

  String modeStr;
  if (extractStringField(cmd, "fan_mode", modeStr) || extractStringField(cmd, "mode", modeStr)) {
    if (modeStr == "auto") {
      setAutoFanMode();
      updateAutoFanControl(currentTempC, currentDewSpreadC, currentTinyMlRisk);
      updateLcdDisplay();
      return;
    }
  }

  int speedVal = 0;
  if (extractIntField(cmd, "fan_speed", speedVal) ||
      extractIntField(cmd, "speed", speedVal) ||
      extractIntField(cmd, "params", speedVal)) {
    if (speedVal < 0) {
      setAutoFanMode();
      updateAutoFanControl(currentTempC, currentDewSpreadC, currentTinyMlRisk);
    } else {
      setManualFanSpeed(speedVal);
    }
    updateLcdDisplay();
    return;
  }

  Serial.printf("[WARN] Unrecognized command: %s\n", cmd.c_str());
}

void publishTelemetry() {
  int status = dht20.read();
  if (status == DHT20_OK) {
    float t = dht20.getTemperature();
    float h = dht20.getHumidity();
    if (!isnan(t) && !isnan(h) && t > -40.0f && t < 85.0f && h >= 0.0f && h <= 100.0f) {
      currentTempC = t;
      currentHumiPct = h;
    }
  } else {
    Serial.printf("[WARN] DHT20 read status: %d\n", status);
  }

  currentDewPointC = computeDewPointC(currentTempC, currentHumiPct);
  currentDewSpreadC = currentTempC - currentDewPointC;
  currentTinyMlRisk = tinyml_predict_condensation_risk(currentTempC, currentHumiPct);

  updateAutoFanControl(currentTempC, currentDewSpreadC, currentTinyMlRisk);
  updateLcdDisplay();
  refreshWifiStatus();

  const char* riskLabel = alertActive ? "HIGH" : ((currentTinyMlRisk >= 0.45f) ? "MEDIUM" : "LOW");

  char jsonBuf[420];
  snprintf(jsonBuf, sizeof(jsonBuf),
           "{\"fw_version\":\"%s\",\"wifi_connected\":%s,\"wifi_status\":\"%s\",\"ip\":\"%s\","
           "\"temp\":%.2f,\"humi\":%.2f,\"dew_point\":%.2f,\"dew_spread\":%.2f,"
           "\"fan_speed\":%d,\"fan_mode\":\"%s\",\"tinyml_risk\":%.3f,"
           "\"risk_label\":\"%s\",\"alert\":%s}",
           APP_FIRMWARE_VERSION,
           wifiConnectedState ? "true" : "false",
           wifiStatusStr.c_str(),
           wifiIpStr.c_str(),
           currentTempC,
           currentHumiPct,
           currentDewPointC,
           currentDewSpreadC,
           currentFanSpeedPct,
           manualFanOverride ? "MANUAL" : "AUTO",
           currentTinyMlRisk,
           riskLabel,
           alertActive ? "true" : "false");

  Serial.println(jsonBuf);

  if (bleClientConnected && telemetryChar != nullptr) {
    telemetryChar->setValue(reinterpret_cast<uint8_t*>(jsonBuf), strlen(jsonBuf));
    telemetryChar->notify();
  }
}

void processSerialCommands() {
  while (Serial.available() > 0) {
    char c = static_cast<char>(Serial.read());
    if (c == '\r') continue;
    if (c == '\n') {
      handleCommand(serialLineBuffer);
      serialLineBuffer = "";
    } else {
      if (serialLineBuffer.length() < 256) {
        serialLineBuffer += c;
      }
    }
  }
}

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

void initWifiAndOta() {
  refreshWifiStatus();
  if (strlen(WIFI_SSID) == 0) {
    Serial.printf("[WiFi] SSID empty -> status: %s (FW %s)\n", wifiStatusStr.c_str(), APP_FIRMWARE_VERSION);
    return;
  }

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  uint32_t startMs = millis();
  while (WiFi.status() != WL_CONNECTED && (millis() - startMs) < 8000) {
    delay(250);
  }

  refreshWifiStatus();
  if (wifiConnectedState && wifiIpStr != "none") {
    Serial.printf("[WiFi] Connected! IP: %s (status: %s, FW %s)\n",
                  wifiIpStr.c_str(), wifiStatusStr.c_str(), APP_FIRMWARE_VERSION);
    ArduinoOTA.setHostname(OTA_HOSTNAME);
    ArduinoOTA.begin();
    Serial.println("[OTA] Ready");
  } else {
    Serial.printf("[WiFi] Connect timeout, continuing offline | wifi_status=%s | FW=%s\n",
                  wifiStatusStr.c_str(), APP_FIRMWARE_VERSION);
  }
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n[BOOT] YoloUNO ESP32-S3 Microclimate Node starting...");
  Serial.printf("[BOOT] Firmware Version: %s\n", APP_FIRMWARE_VERSION);

  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN, I2C_CLOCK_HZ);
  scanI2cBus();

  dht20.begin();
  lcd.init();
  lcd.backlight();
  lcd.clear();
  lcd.setCursor(0, 0);
  lcd.print("Microclimate IoT");
  lcd.setCursor(0, 1);
  lcd.print("Init sensors...");

  initFanPwm();
  applyFanHardwareOutput(0);

  initBle();
  initWifiAndOta();

  lastTelemetryMs = millis() - TELEMETRY_INTERVAL_MS;
}

void loop() {
  processSerialCommands();

  if (WiFi.status() == WL_CONNECTED) {
    ArduinoOTA.handle();
  }

  uint32_t now = millis();
  if (now - lastTelemetryMs >= TELEMETRY_INTERVAL_MS) {
    lastTelemetryMs = now;
    publishTelemetry();
  }
}