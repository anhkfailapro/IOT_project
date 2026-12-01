#pragma once

#include <stdint.h>

#ifndef DEFAULT_ESPNOW_CHANNEL
#define DEFAULT_ESPNOW_CHANNEL 1
#endif

static constexpr uint8_t RACK_ESPNOW_MAGIC = 0xA6;
static constexpr uint8_t RACK_ESPNOW_VERSION = 1;

enum RackEspnowMsgType : uint8_t {
    MSG_RELAY_CMD = 1,
    MSG_RELAY_ACK = 2,
    MSG_HEARTBEAT  = 3
};

struct __attribute__((packed)) espnow_msg_t {
    uint8_t  magic;
    uint8_t  version;
    uint8_t  msg_type;      // 1 = CMD, 2 = ACK, 3 = HEARTBEAT
    uint8_t  relay_state;   // 0 = OFF, 1 = ON
    uint16_t seq;
    uint16_t reserved;
};