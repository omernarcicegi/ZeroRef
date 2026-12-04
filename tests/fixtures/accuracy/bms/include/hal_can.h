/* A CAN driver delivered as a library: ZeroRef never sees its bodies. */
#ifndef HAL_CAN_H
#define HAL_CAN_H

#include <stdint.h>

typedef struct
{
    uint32_t id;            /* zr-expect: write-only-member uncertain */
    uint16_t length;        /* zr-expect: write-only-member uncertain */
    uint16_t data[8];       /* read back into gTrace */
    uint32_t timestamp;     /* zr-expect: unused-member uncertain */
} CanFrame_t;

extern void HAL_canSend(const CanFrame_t *frame);

#endif
