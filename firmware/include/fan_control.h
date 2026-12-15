#pragma once
// PWM cooling fan: automatic control with hysteresis + timed manual override.
#include <Arduino.h>
#include "config.h"

int clampFanSpeed(int speed);
void initFanPwm();
void applyFanHardwareOutput(int speedPct);
void setManualFanSpeed(int speedPct, uint32_t durationMs = MANUAL_OVERRIDE_DURATION_MS);
void setAutoFanMode();
void updateAutoFanControl(float tempC, float dewSpreadC, float risk);
