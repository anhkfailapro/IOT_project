#include "espnow_link.h"
#include "actuator_ctrl.h"
#include <Arduino.h>
#include <WiFi.h>
#include <esp_now.h>
#include <esp_wifi.h>
#include <esp_idf_version.h>
#include <string.h>

struct PendingCmdItem {
    uint8_t peer_mac[6];
    espnow_msg_t msg;
};

static constexpr size_t CMD_QUEUE_SIZE = 8;

static uint8_t s_main_mac[6] = MAIN_NODE_MAC;
static uint8_t s_channel = ESPNOW_CHANNEL;
static act_state_cb_t s_state_cb = nullptr;

static portMUX_TYPE s_cmd_mux = portMUX_INITIALIZER_UNLOCKED;
static PendingCmdItem s_cmd_queue[CMD_QUEUE_SIZE];
static volatile size_t s_cmd_head = 0;
static volatile size_t s_cmd_tail = 0;

static volatile bool s_tx_done = false;
static volatile esp_now_send_status_t s_last_tx_status = ESP_NOW_SEND_FAIL;

static bool isBroadcastMac(const uint8_t *mac) {
    if (!mac) {
        return false;
    }
    for (int i = 0; i < 6; ++i) {
        if (mac[i] != 0xFF) {
            return false;
        }
    }
    return true;
}

static bool isZeroMac(const uint8_t *mac) {
    if (!mac) {
        return true;
    }
    for (int i = 0; i < 6; ++i) {
        if (mac[i] != 0x00) {
            return false;
        }
    }
    return true;
}

static bool ensurePeer(const uint8_t *mac, uint8_t channel) {
    if (!mac || isZeroMac(mac)) {
        return false;
    }
    if (esp_now_is_peer_exist(mac)) {
        return true;
    }

    esp_now_peer_info_t peer_info;
    memset(&peer_info, 0, sizeof(peer_info));
    memcpy(peer_info.peer_addr, mac, 6);
    peer_info.channel = channel;
    peer_info.ifidx = WIFI_IF_STA;
    peer_info.encrypt = false;

    esp_err_t err = esp_now_add_peer(&peer_info);
    if (err != ESP_OK) {
        Serial.printf("[ACT-ESPNOW] esp_now_add_peer failed (%02X:%02X:%02X:%02X:%02X:%02X): %d\n",
                      mac[0], mac[1], mac[2], mac[3], mac[4], mac[5], (int)err);
        return false;
    }
    return true;
}

static void enqueueCmdFromIsr(const uint8_t *src_mac, const espnow_msg_t &msg) {
    portENTER_CRITICAL(&s_cmd_mux);
    size_t next_head = (s_cmd_head + 1) % CMD_QUEUE_SIZE;
    if (next_head != s_cmd_tail) {
        memcpy(s_cmd_queue[s_cmd_head].peer_mac, src_mac, 6);
        s_cmd_queue[s_cmd_head].msg = msg;
        s_cmd_head = next_head;
    }
    portEXIT_CRITICAL(&s_cmd_mux);
}

static bool dequeueCmd(uint8_t *out_mac, espnow_msg_t *out_msg) {
    bool has_item = false;
    portENTER_CRITICAL(&s_cmd_mux);
    if (s_cmd_tail != s_cmd_head) {
        memcpy(out_mac, s_cmd_queue[s_cmd_tail].peer_mac, 6);
        *out_msg = s_cmd_queue[s_cmd_tail].msg;
        s_cmd_tail = (s_cmd_tail + 1) % CMD_QUEUE_SIZE;
        has_item = true;
    }
    portEXIT_CRITICAL(&s_cmd_mux);
    return has_item;
}

#if ESP_IDF_VERSION_MAJOR >= 5
static void onDataRecv(const esp_now_recv_info_t *info, const uint8_t *data, int data_len) {
    const uint8_t *mac_addr = info ? info->src_addr : nullptr;
#else
static void onDataRecv(const uint8_t *mac_addr, const uint8_t *data, int data_len) {
#endif
    if (!mac_addr || !data || data_len != (int)sizeof(espnow_msg_t)) {
        return;
    }

    espnow_msg_t msg;
    memcpy(&msg, data, sizeof(espnow_msg_t));

    if (msg.magic != RACK_ESPNOW_MAGIC || msg.version != RACK_ESPNOW_VERSION) {
        return;
    }

    if (msg.msg_type == MSG_RELAY_CMD) {
        enqueueCmdFromIsr(mac_addr, msg);
    }
}

#if ESP_IDF_VERSION >= ESP_IDF_VERSION_VAL(5, 5, 0)
static void onDataSent(const esp_now_send_info_t *tx_info, esp_now_send_status_t status) {
    (void)tx_info;
#else
static void onDataSent(const uint8_t *mac_addr, esp_now_send_status_t status) {
    (void)mac_addr;
#endif
    s_last_tx_status = status;
    s_tx_done = true;
}

bool actEspnowInit(uint8_t channel, act_state_cb_t on_state_changed) {
    s_channel = (channel > 0) ? channel : ESPNOW_CHANNEL;
    s_state_cb = on_state_changed;

    WiFi.disconnect();
    WiFi.mode(WIFI_STA);
    delay(50);

    esp_err_t ch_err = esp_wifi_set_channel(s_channel, WIFI_SECOND_CHAN_NONE);
    if (ch_err != ESP_OK) {
        Serial.printf("[ACT-ESPNOW] esp_wifi_set_channel(%u) warning: %d\n", s_channel, (int)ch_err);
    }

    esp_err_t init_err = esp_now_init();
    if (init_err != ESP_OK) {
        Serial.printf("[ACT-ESPNOW] esp_now_init failed: %d\n", (int)init_err);
        return false;
    }

    esp_now_register_recv_cb(onDataRecv);
    esp_now_register_send_cb(onDataSent);

    if (!isBroadcastMac(s_main_mac) && !isZeroMac(s_main_mac)) {
        ensurePeer(s_main_mac, s_channel);
    }

    Serial.printf("[ACT-ESPNOW] Ready on channel %u, STA MAC: %s\n",
                  s_channel, WiFi.macAddress().c_str());
    return true;
}

bool actEspnowSendState(const uint8_t *peer_mac, uint16_t seq, uint8_t relay_state) {
    const uint8_t *target = nullptr;
    if (peer_mac && !isZeroMac(peer_mac) && !isBroadcastMac(peer_mac)) {
        target = peer_mac;
    } else if (!isZeroMac(s_main_mac) && !isBroadcastMac(s_main_mac)) {
        target = s_main_mac;
    }

    if (!target) {
        Serial.println("[ACT-ESPNOW] No valid unicast peer MAC to send ACK");
        return false;
    }

    if (!ensurePeer(target, s_channel)) {
        return false;
    }

    espnow_msg_t reply;
    memset(&reply, 0, sizeof(reply));
    reply.magic = RACK_ESPNOW_MAGIC;
    reply.version = RACK_ESPNOW_VERSION;
    reply.msg_type = MSG_RELAY_ACK;
    reply.relay_state = (relay_state != 0) ? 1 : 0;
    reply.seq = seq;

    s_tx_done = false;
    s_last_tx_status = ESP_NOW_SEND_FAIL;

    esp_err_t res = esp_now_send(target, (const uint8_t *)&reply, sizeof(reply));
    if (res != ESP_OK) {
        Serial.printf("[ACT-ESPNOW] esp_now_send failed: %d\n", (int)res);
        return false;
    }

    uint32_t start_ms = millis();
    while (!s_tx_done && (millis() - start_ms < 100)) {
        delay(1);
    }

    bool ok = s_tx_done && (s_last_tx_status == ESP_NOW_SEND_SUCCESS);
    Serial.printf("[ACT-ESPNOW] ACK seq=%u state=%u -> %s\n",
                  seq, reply.relay_state, ok ? "OK" : "FAIL");
    return ok;
}

void actEspnowLoop(void) {
    uint8_t peer[6];
    espnow_msg_t cmd;

    while (dequeueCmd(peer, &cmd)) {
        uint8_t target_state = (cmd.relay_state != 0) ? 1 : 0;
        Serial.printf("[ACT-ESPNOW] CMD seq=%u target=%u from %02X:%02X:%02X:%02X:%02X:%02X\n",
                      cmd.seq, target_state,
                      peer[0], peer[1], peer[2], peer[3], peer[4], peer[5]);

        actuatorSetState(target_state);
        uint8_t actual_state = (actuatorGetState() != 0) ? 1 : 0;

        if (s_state_cb) {
            s_state_cb(cmd.seq, actual_state);
        }

        actEspnowSendState(peer, cmd.seq, actual_state);
    }
}