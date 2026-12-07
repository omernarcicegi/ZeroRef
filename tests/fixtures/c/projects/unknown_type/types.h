#ifndef TYPES_H
#define TYPES_H

/* Defines Uint16; not on the include path, so Uint16 is unknown. */
#include "device_types.h"

typedef struct
{
    Uint16 overVoltage;
    Uint16 underVoltage;
} faultCounters_t;

#endif
