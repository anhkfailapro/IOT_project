#pragma once
// ==================== FIRMWARE & PIN CONFIGURATION ====================
#include <Arduino.h>

#ifndef FIRMWARE_VERSION
#define FIRMWARE_VERSION "dev"
#endif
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

constexpr uint32_t TELEMETRY_INTERVAL_MS = 2000;
constexpr uint32_t MANUAL_OVERRIDE_DURATION_MS = 60000; // 60s override before returning to AUTO

constexpr const char* OTA_HOSTNAME = "yolouno-microclimate";
