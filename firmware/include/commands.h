#pragma once
// Commands from the gateway over USB serial: "auto", {"fan_speed":n}, {"mode":"auto"}, "ota".
#include <Arduino.h>

bool extractIntField(const String& payload, const char* key, int& outVal);
bool extractStringField(const String& payload, const char* key, String& outVal);
void handleCommand(const String& rawCmd);
void processSerialCommands();
