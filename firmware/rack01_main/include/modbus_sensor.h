// TODO [Guessing]: Member A module - confirm hardware/pins in lab
#pragma once
#include <stdbool.h>

typedef struct {
    bool ok;
    float temperature; // °C, 1 decimal
    float humidity;    // %RH, 1 decimal
} rack_climate_t;

// [Guessing] Pins and Modbus registers are placeholders until confirmed in lab.
#ifndef MODBUS_RX_PIN
#define MODBUS_RX_PIN -1
#endif

#ifndef MODBUS_TX_PIN
#define MODBUS_TX_PIN -1
#endif

#ifndef MODBUS_DE_RE_PIN
#define MODBUS_DE_RE_PIN -1
#endif

#ifndef MODBUS_SLAVE_ADDR
#define MODBUS_SLAVE_ADDR 1
#endif

void modbusSensorInit();
rack_climate_t modbusSensorRead();