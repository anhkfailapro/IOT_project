// TODO [Guessing]: Actuator node header - confirm relay/fan pin in lab
#pragma once
#include <stdbool.h>
#include <stdint.h>

// [Guessing] Relay/fan GPIO pin is a placeholder until confirmed in lab.
#ifndef ACTUATOR_PIN
#define ACTUATOR_PIN -1
#endif

// [Guessing] Active-high assumed; verify relay module logic level in lab.
#ifndef ACTUATOR_ACTIVE_HIGH
#define ACTUATOR_ACTIVE_HIGH 1
#endif

void actuatorInit();
bool actuatorSetState(uint8_t state);
uint8_t actuatorGetState();