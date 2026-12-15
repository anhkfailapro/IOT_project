#pragma once
// WiFi station + ArduinoOTA (port 3232), used by the gateway OTA flow.

void refreshWifiStatus();
void initWifiAndOta();
void handleOta();
