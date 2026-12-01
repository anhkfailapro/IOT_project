// TODO [Guessing]: Member A module - confirm hardware/pins in lab
#pragma once
#include <stdbool.h>
#include <stdint.h>

typedef struct {
    bool sensor_ok;
    float temperature;
    float humidity;
    uint8_t relay_state;
    uint32_t uptime_sec;
} rack_web_status_t;

typedef bool (*web_relay_cmd_cb_t)(uint8_t target_state, uint8_t *out_actual_state);

// [Guessing] Default port 80 and credentials from secrets.h (fallback placeholders).
#ifndef WEBUI_PORT
#define WEBUI_PORT 80
#endif

#ifndef WEBUI_AUTH_USER
#define WEBUI_AUTH_USER "admin"
#endif

#ifndef WEBUI_AUTH_PASS
#define WEBUI_AUTH_PASS "<WEBUI_PASS>"
#endif

bool localWebserverInit(uint16_t port, web_relay_cmd_cb_t on_relay_cmd);
void localWebserverLoop();
void localWebserverUpdateStatus(const rack_web_status_t *status);