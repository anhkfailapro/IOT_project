#include "wifi_ota.h"

#include <WiFi.h>
#include <ArduinoOTA.h>
#include <cstring>

#include "app_state.h"
#include "config.h"

// WiFi credentials live in include/secrets.h (git-ignored, see secrets.example.h).
#if __has_include("secrets.h")
#include "secrets.h"
#endif
#ifndef WIFI_SSID
#define WIFI_SSID ""
#endif
#ifndef WIFI_PASS
#define WIFI_PASS ""
#endif

void refreshWifiStatus() {
  if (WiFi.status() == WL_CONNECTED) {
    IPAddress ip = WiFi.localIP();
    wifiIpStr = ip.toString();
    if (wifiIpStr != "0.0.0.0" && wifiIpStr.length() > 0) {
      wifiConnectedState = true;
      wifiStatusStr = "CONNECTED (" + wifiIpStr + ")";
      return;
    }
    wifiConnectedState = true;
    wifiStatusStr = "CONNECTED (NO_IP)";
    return;
  }

  wifiConnectedState = false;
  wifiIpStr = "none";
  wifiStatusStr = "DISCONNECTED / NO_IP";
}

void initWifiAndOta() {
  refreshWifiStatus();
  if (strlen(WIFI_SSID) == 0) {
    Serial.printf("[WiFi] SSID empty -> status: %s (FW %s)\n", wifiStatusStr.c_str(), APP_FIRMWARE_VERSION);
    return;
  }

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  uint32_t startMs = millis();
  while (WiFi.status() != WL_CONNECTED && (millis() - startMs) < 8000) {
    delay(250);
  }

  refreshWifiStatus();
  if (wifiConnectedState && wifiIpStr != "none") {
    Serial.printf("[WiFi] Connected! IP: %s (status: %s, FW %s)\n",
                  wifiIpStr.c_str(), wifiStatusStr.c_str(), APP_FIRMWARE_VERSION);
    ArduinoOTA.setHostname(OTA_HOSTNAME);
    ArduinoOTA.begin();
    Serial.println("[OTA] Ready");
  } else {
    Serial.printf("[WiFi] Connect timeout, continuing offline | wifi_status=%s | FW=%s\n",
                  wifiStatusStr.c_str(), APP_FIRMWARE_VERSION);
  }
}

void handleOta() {
  if (WiFi.status() == WL_CONNECTED) {
    ArduinoOTA.handle();
  }
}
