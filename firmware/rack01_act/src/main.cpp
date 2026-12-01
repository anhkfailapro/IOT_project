// TODO [Guessing]: Actuator node implementation - no secrets in this file
#include <Arduino.h>
#include "actuator_ctrl.h"
#include "espnow_link.h"

static void handleStateChanged(uint16_t seq, uint8_t relay_state) {
    Serial.printf("[T06-ACT] Applied cmd seq=%u -> relay_state=%u\n", seq, relay_state);
}

void setup() {
    Serial.begin(115200);
    actuatorInit();
    actEspnowInit(ESPNOW_CHANNEL, handleStateChanged);
}

void loop() {
    actEspnowLoop();
    delay(10);
}