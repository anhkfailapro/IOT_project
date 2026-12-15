#include "fan_control.h"

#include "app_state.h"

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

void setManualFanSpeed(int speedPct, uint32_t durationMs) {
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
