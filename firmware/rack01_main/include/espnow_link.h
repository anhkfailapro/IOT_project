// TODO [Guessing]: Member A module - confirm hardware/pins in lab
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "espnow_protocol.h"

// [Guessing] Replace with ESP32 #2 (rack01-act) STA MAC address when testing two boards.
#ifndef ACT_NODE_MAC
#define ACT_NODE_MAC {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF}
#endif

// [Likely] Must match Wi-Fi router channel when STA is connected.
#ifndef DEFAULT_ESPNOW_CHANNEL
#define DEFAULT_ESPNOW_CHANNEL 1
#endif

typedef struct {
    bool ack_received;
    bool tx_ok;
    uint16_t seq;
    uint8_t relay_state;
} espnow_cmd_result_t;

bool mainEspnowInit(uint8_t channel);
void mainEspnowLoop();
espnow_cmd_result_t mainEspnowSendRelayCmd(uint8_t target_state, uint8_t max_retries, uint32_t ack_timeout_ms);
uint8_t mainEspnowLastRelayState();