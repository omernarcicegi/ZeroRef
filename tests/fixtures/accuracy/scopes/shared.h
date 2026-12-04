/* Names that repeat across scopes, and language corners. */
#ifndef SHARED_H
#define SHARED_H

#include <stdint.h>
#include <string.h>

typedef struct
{
    uint16_t count;         /* read */
    uint16_t limit;         /* zr-expect: write-only-member */
} Counter_t;

typedef struct
{
    uint16_t count;         /* zr-expect: write-only-member */
    uint16_t level;         /* read only by sizeof */
    uint16_t total;         /* compound assignment reads it */
} Meter_t;

typedef struct
{
    uint16_t x;             /* read through a pointer to a pointer */
    uint16_t y;             /* zr-expect: write-only-member */
} Point_t;

typedef struct
{
    Point_t origin;         /* written as part of origin.y, read as origin.x */
    uint16_t width;         /* zr-expect: unused-member */
} Box_t;

typedef struct
{
    uint16_t a;             /* zr-expect: write-only-member uncertain */
    uint16_t b;             /* zr-expect: write-only-member uncertain */
} Pair_t;

typedef union
{
    float asFloat;          /* zr-expect: write-only-member uncertain */
    uint32_t asBits;
} FloatBits_t;

typedef struct
{
    uint16_t first;         /* set by a compound literal */
    uint16_t second;        /* zr-expect: unused-member */
} Duo_t;

/* Every unit that includes the header gets its own copy, and none reads it. */
static uint16_t sNeverRead;         /* zr-expect: unused-static */

extern uint16_t count;
uint16_t Counter_next(Counter_t *counter);
uint16_t First_run(void);
uint16_t Second_run(void);

#endif
