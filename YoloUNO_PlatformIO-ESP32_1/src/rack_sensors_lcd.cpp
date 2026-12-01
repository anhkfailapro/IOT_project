#include "rack_sensors_lcd.h"
#include <Arduino.h>
#include <Wire.h>
#include <stdio.h>
#include "DHT20.h"
#include "LiquidCrystal_I2C.h"

static DHT20 s_dht20;
static LiquidCrystal_I2C *s_lcd = nullptr;
static bool s_dht_ok = false;
static bool s_lcd_ok = false;
static int s_sda_pin = 11;
static int s_scl_pin = 12;

static bool probeI2cAddr(uint8_t addr) {
    Wire.beginTransmission(addr);
    return (Wire.endTransmission() == 0);
}

void rackSensorsLcdInit(int sda_pin, int scl_pin, uint8_t lcd_addr) {
    s_sda_pin = sda_pin;
    s_scl_pin = scl_pin;

    Wire.begin(s_sda_pin, s_scl_pin);

    uint8_t resolved_addr = lcd_addr;
    if (!probeI2cAddr(resolved_addr)) {
        const uint8_t candidates[] = {0x27, 0x3F, 0x21};
        for (size_t i = 0; i < sizeof(candidates) / sizeof(candidates[0]); i++) {
            if (probeI2cAddr(candidates[i])) {
                resolved_addr = candidates[i];
                break;
            }
        }
    }

    Serial.printf("[LCD] Using I2C addr 0x%02X on SDA=%d, SCL=%d\n",
                  resolved_addr, s_sda_pin, s_scl_pin);

    if (s_lcd != nullptr) {
        delete s_lcd;
        s_lcd = nullptr;
    }

    s_lcd = new LiquidCrystal_I2C(resolved_addr, 16, 2);
    if (s_lcd != nullptr) {
        s_lcd->begin();
        // Khôi phục chân SDA/SCL của ESP32-S3 sau khi LiquidCrystal_I2C::begin() gọi Wire.begin()
        Wire.begin(s_sda_pin, s_scl_pin);
        s_lcd->backlight();
        s_lcd->setCursor(0, 0);
        s_lcd->print("Rack IoT Main   ");
        s_lcd->setCursor(0, 1);
        s_lcd->print("Init DHT20/LCD  ");
        s_lcd_ok = true;
    }

    s_dht_ok = s_dht20.begin();
    Wire.begin(s_sda_pin, s_scl_pin);
    if (!s_dht_ok) {
        Serial.println("[DHT20] Init failed - check wiring, SDA/SCL pins, and 0x38 address");
    }
}

rack_climate_t rackSensorsReadClimate(void) {
    rack_climate_t out = {false, 0.0f, 0.0f};

    if (!s_dht_ok) {
        s_dht_ok = s_dht20.begin();
    }

    if (s_dht_ok && s_dht20.read() == DHT20_OK) {
        float t = s_dht20.getTemperature();
        float h = s_dht20.getHumidity();
        if (t > -40.0f && t < 125.0f && h >= 0.0f && h <= 100.0f) {
            out.ok = true;
            out.temperature = t;
            out.humidity = h;
        }
    }

    return out;
}

void rackLcdUpdate(const rack_climate_t *reading, uint8_t relay_state, uint32_t uptime_sec) {
    if (!s_lcd_ok || s_lcd == nullptr) {
        return;
    }

    Wire.begin(s_sda_pin, s_scl_pin);

    char line0[17];
    char line1[17];

    if (reading != nullptr && reading->ok) {
        snprintf(line0, sizeof(line0), "T:%5.1fC H:%4.1f%%", reading->temperature, reading->humidity);
    } else {
        snprintf(line0, sizeof(line0), "DHT20 NO DATA   ");
    }

    snprintf(line1, sizeof(line1), "RELAY:%s UP:%4lu",
             relay_state ? "ON " : "OFF",
             (unsigned long)(uptime_sec % 10000UL));

    s_lcd->setCursor(0, 0);
    s_lcd->print(line0);
    s_lcd->setCursor(0, 1);
    s_lcd->print(line1);
}