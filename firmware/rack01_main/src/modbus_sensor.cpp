// TODO [Guessing]: Member A implementation - no secrets in this file
#include "modbus_sensor.h"
#include <Arduino.h>
#include <math.h>

#if !defined(USE_MOCK_HARDWARE) || (USE_MOCK_HARDWARE == 0)
#include <ModbusMaster.h>
static ModbusMaster s_node;
static int s_de_pin = MODBUS_DE_RE_PIN;

static void preTransmission() {
    if (s_de_pin >= 0) {
        digitalWrite(s_de_pin, HIGH);
    }
}

static void postTransmission() {
    if (s_de_pin >= 0) {
        digitalWrite(s_de_pin, LOW);
    }
}
#endif

static float round1Decimal(float value) {
    return roundf(value * 10.0f) / 10.0f;
}

void modbusSensorInit() {
#if defined(USE_MOCK_HARDWARE) && (USE_MOCK_HARDWARE == 1)
    Serial.println("[T02] Mock sensor mode enabled");
#else
    if (MODBUS_RX_PIN < 0 || MODBUS_TX_PIN < 0) {
        Serial.println("[T02] Modbus pins not set; skip hardware init");
        return;
    }
    if (s_de_pin >= 0) {
        pinMode(s_de_pin, OUTPUT);
        digitalWrite(s_de_pin, LOW);
    }
    // [Guessing] Baudrate 9600 8N1 is common; verify sensor datasheet in lab.
    Serial1.begin(9600, SERIAL_8N1, MODBUS_RX_PIN, MODBUS_TX_PIN);
    s_node.begin(MODBUS_SLAVE_ADDR, Serial1);
    s_node.preTransmission(preTransmission);
    s_node.postTransmission(postTransmission);
#endif
}

rack_climate_t modbusSensorRead() {
    rack_climate_t reading = {false, 0.0f, 0.0f};

#if defined(USE_MOCK_HARDWARE) && (USE_MOCK_HARDWARE == 1)
    uint32_t t_sec = millis() / 1000;
    float temp = 26.5f + 0.3f * sinf((float)t_sec * 0.1f);
    float hum = 58.0f + 1.5f * cosf((float)t_sec * 0.08f);
    reading.temperature = round1Decimal(temp);
    reading.humidity = round1Decimal(hum);
    reading.ok = true;
    return reading;
#else
    if (MODBUS_RX_PIN < 0 || MODBUS_TX_PIN < 0) {
        return reading;
    }
    // [Guessing] Register address 0x0000 with count 2 and x0.1 scale; verify in lab.
    uint8_t status = s_node.readHoldingRegisters(0x0000, 2);
    if (status == s_node.ku8MBSuccess) {
        uint16_t raw_temp = s_node.getResponseBuffer(0);
        uint16_t raw_hum = s_node.getResponseBuffer(1);
        reading.temperature = round1Decimal((float)((int16_t)raw_temp) * 0.1f);
        reading.humidity = round1Decimal((float)raw_hum * 0.1f);
        reading.ok = true;
    }
    return reading;
#endif
}