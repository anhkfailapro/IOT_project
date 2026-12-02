#include "espnow_link.h"
#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <esp_idf_version.h>
#include <string.h>

static uint8_t s_act_mac[6] = ACT_NODE_MAC;
static uint8_t s_channel = DEFAULT_ESPNOW_CHANNEL;
static uint16_t s_next_seq = 1;
static uint8_t s_last_relay_state = 0;

static volatile bool s_tx_done = false;
static volatile bool s_tx_success = false;

static volatile bool s_ack_received = false;
static volatile uint16_t s_ack_seq = 0;
static volatile uint8_t s_ack_relay_state = 0;

static bool isBroadcastMac(const uint8_t *mac) {
    for (int i = 0; i < 6; ++i) {
        if (mac[i] != 0xFF) {
            return false;
        }
    }
    return true;
}

static bool ensureActPeer() {
    if (isBroadcastMac(s_act_mac)) {
        return false;
    }
    if (esp_now_is_peer_exist(s_act_mac)) {
        return true;
    }
    esp_now_peer_info_t peer_info = {};
    memcpy(peer_info.peer_addr, s_act_mac, 6);
    // 0 = use the current channel, which follows the router after WiFi connects.
    peer_info.channel = 0;
    peer_info.ifidx = WIFI_IF_STA;
    peer_info.encrypt = false;
    return (esp_now_add_peer(&peer_info) == ESP_OK);
}

#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 5, 0)
static void onDataSent(const esp_now_send_info_t *tx_info, esp_now_send_status_t status) {
    (void)tx_info;
#else
static void onDataSent(const uint8_t *mac_addr, esp_now_send_status_t status) {
    (void)mac_addr;
#endif
    s_tx_success = (status == ESP_NOW_SEND_SUCCESS);
    s_tx_done = true;
}

#if ESP_IDF_VERSION_MAJOR >= 5
static void onDataRecv(const esp_now_recv_info_t *info, const uint8_t *data, int data_len) {
    (void)info;
#else
static void onDataRecv(const uint8_t *mac_addr, const uint8_t *data, int data_len) {
    (void)mac_addr;
#endif
    if (!data || data_len != (int)sizeof(espnow_msg_t)) {
        return;
    }
    espnow_msg_t msg;
    memcpy(&msg, data, sizeof(espnow_msg_t));

    if (msg.magic != RACK_ESPNOW_MAGIC || msg.version != RACK_ESPNOW_VERSION) {
        return;
    }

    if (msg.msg_type == MSG_RELAY_ACK) {
        s_ack_seq = msg.seq;
        s_ack_relay_state = (msg.relay_state != 0) ? 1 : 0;
        s_ack_received = true;
    }
}

bool mainEspnowInit(uint8_t channel) {
    s_channel = channel;
    WiFi.mode(WIFI_STA);
    esp_wifi_set_channel(s_channel, WIFI_SECOND_CHAN_NONE);

    if (esp_now_init() != ESP_OK) {
        Serial.println("[T06-MAIN] esp_now_init failed");
        return false;
    }

    esp_now_register_send_cb(onDataSent);
    esp_now_register_recv_cb(onDataRecv);

    if (!ensureActPeer()) {
        Serial.println("[T06-MAIN] ACT_NODE_MAC not set (placeholder FF:FF:FF:FF:FF:FF)");
    }

    Serial.printf("[T06-MAIN] Ready on channel %u, MAC: %s\n", s_channel, WiFi.macAddress().c_str());
    return true;
}

espnow_cmd_result_t mainEspnowSendRelayCmd(uint8_t target_state, uint8_t max_retries, uint32_t ack_timeout_ms) {
    espnow_cmd_result_t result = {false, false, 0, s_last_relay_state};
    uint16_t seq = s_next_seq++;
    result.seq = seq;

    uint8_t desired = (target_state != 0) ? 1 : 0;
    uint8_t attempts = (max_retries == 0) ? 1 : max_retries;

    if (!ensureActPeer()) {
        return result;
    }

    espnow_msg_t cmd;
    memset(&cmd, 0, sizeof(cmd));
    cmd.magic = RACK_ESPNOW_MAGIC;
    cmd.version = RACK_ESPNOW_VERSION;
    cmd.msg_type = MSG_RELAY_CMD;
    cmd.relay_state = desired;
    cmd.seq = seq;

    for (uint8_t attempt = 0; attempt < attempts; ++attempt) {
        s_tx_done = false;
        s_tx_success = false;
        s_ack_received = false;

        if (esp_now_send(s_act_mac, (const uint8_t *)&cmd, sizeof(cmd)) != ESP_OK) {
            continue;
        }

        uint32_t tx_start = millis();
        while (!s_tx_done && (millis() - tx_start < 200)) {
            delay(5);
        }
        result.tx_ok = s_tx_done && s_tx_success;
        if (!result.tx_ok) {
            continue;
        }

        uint32_t ack_start = millis();
        while (millis() - ack_start < ack_timeout_ms) {
            if (s_ack_received && s_ack_seq == seq) {
                s_last_relay_state = s_ack_relay_state;
                result.relay_state = s_last_relay_state;
                result.ack_received = true;
                return result;
            }
            delay(5);
        }
    }

    return result;
}

uint8_t mainEspnowLastRelayState() {
    return s_last_relay_state;
}

void mainEspnowLoop() {
    if (s_ack_received) {
        s_last_relay_state = s_ack_relay_state;
        s_ack_received = false;
    }
}
