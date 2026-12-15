#pragma once
// DHT20 temperature / humidity sensor, dew point, I2C bus scan.

void initSensors();
void scanI2cBus();
float computeDewPointC(float tempC, float humiPct);
// Read DHT20, update dew point / spread and the TinyML risk in app_state.
void updateMeasurements();
