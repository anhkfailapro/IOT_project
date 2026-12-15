#include "commands.h"

#include "app_state.h"
#include "config.h"
#include "fan_control.h"
#include "lcd_display.h"
#include "wifi_ota.h"

static String serialLineBuffer;

bool extractIntField(const String& payload, const char* key, int& outVal) {
  String pattern = String("\"") + key + "\"";
  int keyPos = payload.indexOf(pattern);
  if (keyPos < 0) return false;

  int colonPos = payload.indexOf(':', keyPos + pattern.length());
  if (colonPos < 0) return false;

  int idx = colonPos + 1;
  while (idx < static_cast<int>(payload.length()) &&
         (payload[idx] == ' ' || payload[idx] == '\t' || payload[idx] == '"')) {
    idx++;
  }

  String numStr;
  if (idx < static_cast<int>(payload.length()) && (payload[idx] == '-' || payload[idx] == '+')) {
    numStr += payload[idx++];
  }
  while (idx < static_cast<int>(payload.length()) && isDigit(payload[idx])) {
    numStr += payload[idx++];
  }

  if (numStr.length() == 0) return false;
  outVal = numStr.toInt();
  return true;
}

bool extractStringField(const String& payload, const char* key, String& outVal) {
  String pattern = String("\"") + key + "\"";
  int keyPos = payload.indexOf(pattern);
  if (keyPos < 0) return false;

  int colonPos = payload.indexOf(':', keyPos + pattern.length());
  if (colonPos < 0) return false;

  int firstQuote = payload.indexOf('"', colonPos + 1);
  if (firstQuote < 0) return false;

  int secondQuote = payload.indexOf('"', firstQuote + 1);
  if (secondQuote < 0) return false;

  outVal = payload.substring(firstQuote + 1, secondQuote);
  outVal.trim();
  outVal.toLowerCase();
  return true;
}

void handleCommand(const String& rawCmd) {
  String cmd = rawCmd;
  cmd.trim();
  if (cmd.length() == 0) return;

  String lowerCmd = cmd;
  lowerCmd.toLowerCase();

  if (lowerCmd.indexOf("ota") >= 0 || lowerCmd.indexOf("fw_update") >= 0) {
    refreshWifiStatus();
    Serial.printf("[OTA CHECK] FW=%s | wifi_status=%s | ip=%s\n",
                  APP_FIRMWARE_VERSION, wifiStatusStr.c_str(), wifiIpStr.c_str());
    return;
  }

  if (lowerCmd == "auto" || lowerCmd == "mode:auto") {
    setAutoFanMode();
    updateAutoFanControl(currentTempC, currentDewSpreadC, currentTinyMlRisk);
    updateLcdDisplay();
    return;
  }

  String modeStr;
  if (extractStringField(cmd, "fan_mode", modeStr) || extractStringField(cmd, "mode", modeStr)) {
    if (modeStr == "auto") {
      setAutoFanMode();
      updateAutoFanControl(currentTempC, currentDewSpreadC, currentTinyMlRisk);
      updateLcdDisplay();
      return;
    }
  }

  int speedVal = 0;
  if (extractIntField(cmd, "fan_speed", speedVal) ||
      extractIntField(cmd, "speed", speedVal) ||
      extractIntField(cmd, "params", speedVal)) {
    if (speedVal < 0) {
      setAutoFanMode();
      updateAutoFanControl(currentTempC, currentDewSpreadC, currentTinyMlRisk);
    } else {
      setManualFanSpeed(speedVal);
    }
    updateLcdDisplay();
    return;
  }

  Serial.printf("[WARN] Unrecognized command: %s\n", cmd.c_str());
}

void processSerialCommands() {
  while (Serial.available() > 0) {
    char c = static_cast<char>(Serial.read());
    if (c == '\r') continue;
    if (c == '\n') {
      handleCommand(serialLineBuffer);
      serialLineBuffer = "";
    } else {
      if (serialLineBuffer.length() < 256) {
        serialLineBuffer += c;
      }
    }
  }
}
