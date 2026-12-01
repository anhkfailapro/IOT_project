#pragma once

#include <stdbool.h>
#include <stdint.h>
#include "espnow_protocol.h"

#ifndef MAIN_NODE_MAC
#define MAIN_NODE_MAC {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF}
#endif

#ifndef ESPNOW_CHANNEL
#define ESPNOW_CHANNEL DEFAULT_ESPNOW_CHANNEL
#endif

typedef void (*act_state_cb_t)(uint16_t seq, uint8_t relay_state);

bool actEspnowInit(uint8_t channel, act_state_cb_t on_state_changed);
void actEspnowLoop(void);
bool actEspnowSendState(const uint8_t *peer_mac, uint16_t seq, uint8_t relay_state);