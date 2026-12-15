// YoloUNO ESP32-S3 rack microclimate node.
// setup() starts every module; loop() reads gateway commands, serves OTA
// and publishes telemetry every TELEMETRY_INTERVAL_MS.
#include <Arduino.h>

#include "commands.h"
#include "config.h"
#include "fan_control.h"
#include "lcd_display.h"
#include "sensors.h"
#include "telemetry.h"
#include "wifi_ota.h"

static uint32_t lastTelemetryMs = 0;

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n[BOOT] YoloUNO ESP32-S3 Microclimate Node starting...");
  Serial.printf("[BOOT] Firmware Version: %s\n", APP_FIRMWARE_VERSION);

  initSensors();
  initLcd();

  initFanPwm();
  applyFanHardwareOutput(0);

  initWifiAndOta();

  lastTelemetryMs = millis() - TELEMETRY_INTERVAL_MS;
}

void loop() {
  processSerialCommands();
  handleOta();

  uint32_t now = millis();
  if (now - lastTelemetryMs >= TELEMETRY_INTERVAL_MS) {
    lastTelemetryMs = now;
    publishTelemetry();
  }
}
