#include "shared.h"

uint16_t count;                     /* the global named like members, read in second.c */
static uint16_t sLocalName;         /* zr-expect: unused-static */
static uint16_t sShared;            /* read here */
/* Its own initializer is part of its declaration, so nothing refers to it. */
uint16_t gInitialized = 5U;         /* zr-expect: unused-global */
Meter_t gMeter;
Box_t gBox;
Pair_t gLeft, gRight;
FloatBits_t gBits;
Duo_t gDuo;

uint16_t Counter_next(Counter_t *counter)
{
    counter->count = (uint16_t)(counter->count + 1U);
    return counter->count;
}

static uint16_t readThrough(Point_t **point)
{
    return (*point)->x;
}

uint16_t First_run(void)
{
    Point_t point;
    Point_t *pointer = &point;

    point.y = 2U;
    gMeter.count = 1U;
    gMeter.total += 3U;
    gBox.origin.y = 1U;
    gLeft.a = 1U;
    gLeft.b = 2U;
    gRight = gLeft;
    gBits.asFloat = 1.5f;
    gDuo = (Duo_t){ .first = 1U };
    return (uint16_t)(readThrough(&pointer) + sizeof(gMeter.level) + gMeter.total + sShared
        + gBox.origin.x + (uint16_t)memcmp(&gLeft, &gRight, sizeof gLeft) + (uint16_t)gBits.asBits
        + gDuo.first);
}
