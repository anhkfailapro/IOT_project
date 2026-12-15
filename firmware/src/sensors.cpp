#include "sensors.h"

#include <Wire.h>
#include <DHT20.h>
#include <cmath>

#include "app_state.h"
#include "config.h"
#include "tinyml_microclimate_model.h"

static DHT20 dht20;

void initSensors() {
  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN, I2C_CLOCK_HZ);
  scanI2cBus();
  dht20.begin();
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

float computeDewPointC(float tempC, float humiPct) {
  if (isnan(tempC) || isnan(humiPct) || humiPct <= 1.0f) {
    return tempC;
  }
  const float a = 17.625f;
  const float b = 243.04f;
  float gamma = (a * tempC) / (b + tempC) + logf(humiPct / 100.0f);
  return (b * gamma) / (a - gamma);
}

void updateMeasurements() {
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
}
