#include "telemetry.h"

#include "app_state.h"
#include "config.h"
#include "fan_control.h"
#include "lcd_display.h"
#include "sensors.h"
#include "wifi_ota.h"

void publishTelemetry() {
  updateMeasurements();

  updateAutoFanControl(currentTempC, currentDewSpreadC, currentTinyMlRisk);
  updateLcdDisplay();
  refreshWifiStatus();

  const char* riskLabel = alertActive ? "HIGH" : ((currentTinyMlRisk >= 0.45f) ? "MEDIUM" : "LOW");

  char jsonBuf[420];
  snprintf(jsonBuf, sizeof(jsonBuf),
           "{\"fw_version\":\"%s\",\"wifi_connected\":%s,\"wifi_status\":\"%s\",\"ip\":\"%s\","
           "\"temp\":%.2f,\"humi\":%.2f,\"dew_point\":%.2f,\"dew_spread\":%.2f,"
           "\"fan_speed\":%d,\"fan_mode\":\"%s\",\"tinyml_risk\":%.3f,"
           "\"risk_label\":\"%s\",\"alert\":%s}",
           APP_FIRMWARE_VERSION,
           wifiConnectedState ? "true" : "false",
           wifiStatusStr.c_str(),
           wifiIpStr.c_str(),
           currentTempC,
           currentHumiPct,
           currentDewPointC,
           currentDewSpreadC,
           currentFanSpeedPct,
           manualFanOverride ? "MANUAL" : "AUTO",
           currentTinyMlRisk,
           riskLabel,
           alertActive ? "true" : "false");

  Serial.println(jsonBuf);
}
