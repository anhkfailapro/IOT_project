// TODO [Guessing]: Actuator node implementation - no secrets in this file
#include "actuator_ctrl.h"
#include <Arduino.h>

static uint8_t s_relay_state = 0;

static void applyPinLevel(uint8_t state) {
#if !defined(USE_MOCK_HARDWARE) || (USE_MOCK_HARDWARE == 0)
    if (ACTUATOR_PIN >= 0) {
        int level = 0;
        if (state != 0) {
            level = (ACTUATOR_ACTIVE_HIGH != 0) ? HIGH : LOW;
        } else {
            level = (ACTUATOR_ACTIVE_HIGH != 0) ? LOW : HIGH;
        }
        digitalWrite(ACTUATOR_PIN, level);
    }
#else
    (void)state;
#endif
}

void actuatorInit() {
#if !defined(USE_MOCK_HARDWARE) || (USE_MOCK_HARDWARE == 0)
    if (ACTUATOR_PIN >= 0) {
        pinMode(ACTUATOR_PIN, OUTPUT);
    }
#endif
    applyPinLevel(s_relay_state);
}

bool actuatorSetState(uint8_t state) {
    s_relay_state = (state != 0) ? 1 : 0;
    applyPinLevel(s_relay_state);
    return true;
}

uint8_t actuatorGetState() {
    return s_relay_state;
}