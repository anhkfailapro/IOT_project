#pragma once

#include <stdint.h>

typedef struct {
    bool ok;
    float temperature;
    float humidity;
} rack_climate_t;