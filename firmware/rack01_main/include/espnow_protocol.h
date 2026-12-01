#pragma once
#include <stdint.h>

typedef struct __attribute__((packed)) {
    uint8_t  msg_type;    // 1 = cmd (#1 -> #2), 2 = state (#2 -> #1)
    uint16_t seq;
    uint8_t  relay_state; // 0 = off, 1 = on
} espnow_msg_t;
