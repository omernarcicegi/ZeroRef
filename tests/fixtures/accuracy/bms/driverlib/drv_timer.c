#include "drv_timer.h"

static uint32_t sTimerWrites;

void Timer_start(Timer_t *timer)
{
    timer->period = 1000U;
    sTimerWrites = timer->period;
}
