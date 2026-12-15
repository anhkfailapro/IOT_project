#include "app_state.h"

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
