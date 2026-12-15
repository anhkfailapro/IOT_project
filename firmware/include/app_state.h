#pragma once
// ==================== SYSTEM STATE (shared by all modules) ====================
#include <Arduino.h>

extern float currentTempC;
extern float currentHumiPct;
extern float currentDewPointC;
extern float currentDewSpreadC;
extern float currentTinyMlRisk;
extern bool alertActive;

extern int currentFanSpeedPct;
extern bool manualFanOverride;
extern uint32_t manualOverrideUntilMs;

extern bool wifiConnectedState;
extern String wifiStatusStr;
extern String wifiIpStr;
