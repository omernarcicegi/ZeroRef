/* Vendor code: read for its uses, never reported. */
#ifndef DRV_TIMER_H
#define DRV_TIMER_H

#include <stdint.h>

typedef struct
{
    uint32_t period;
    uint32_t unusedByAnyone;
} Timer_t;

void Timer_start(Timer_t *timer);

#endif
