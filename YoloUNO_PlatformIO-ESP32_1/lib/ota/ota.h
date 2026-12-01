#pragma once

#include <stdint.h>

// T14 OTA over the CoreIOT (ThingsBoard) device MQTT API, see data_contract.md §7.
// WiFi must be started by the caller. The OTA package on CoreIOT must use the SHA256 checksum.
typedef struct {
  const char *host;
  uint16_t port;
  const char *token;
  const char *fw_title;
  const char *fw_version;
} ota_config_t;

void ota_begin(const ota_config_t *config);
