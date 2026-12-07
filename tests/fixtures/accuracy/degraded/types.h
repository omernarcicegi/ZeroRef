#ifndef TYPES_H
#define TYPES_H

/* Defines Uint16 and BOARD_LIMIT, but is not on the include path. */
#include "device_types.h"

/* Clang drops every use of a field whose type it does not know. */
typedef struct
{
    Uint16 overVoltage;   /* zr-unevaluated: unused-member invalid-declaration */
    Uint16 underVoltage;  /* zr-unevaluated: unused-member invalid-declaration */
    Uint16 spare;         /* zr-unevaluated: unused-member invalid-declaration */
} faultCounters_t;

typedef struct
{
    int mode;
    int level;  /* zr-unevaluated: write-only-member lost-use */
    int stale;  /* zr-expect: write-only-member uncertain */
} Status_t;

/* Never used, so the name in its body is no use of 'stale'. */
#define PEEK_STALE() (gStatus.stale)

extern faultCounters_t faultCounters;
extern Status_t gStatus;

#endif
