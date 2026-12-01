#pragma once

#include <stdint.h>
#include "rack_climate.h"

void rackSensorsLcdInit(int sda_pin, int scl_pin, uint8_t lcd_addr);
rack_climate_t rackSensorsReadClimate(void);
void rackLcdUpdate(const rack_climate_t *reading, uint8_t relay_state, uint32_t uptime_sec);