/* Variables shared between files, between the C28x and the CLA, and with a library. */
#ifndef SHARED_H
#define SHARED_H

#include <stdint.h>

typedef struct
{
    uint16_t mode;          /* zr-expect: write-only-member */
    uint16_t level;         /* zr-expect: unused-member */
} Settings_t;

extern float gClaIn;
extern float gClaOut;
extern float gClaScratch;
extern uint16_t gNeverUsed;
/* Defined in a library outside the workspace, which may read it: never reported. */
extern uint16_t gLibMode;

#endif
