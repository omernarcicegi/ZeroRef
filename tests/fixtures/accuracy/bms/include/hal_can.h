/* A CAN driver delivered as a library: ZeroRef never sees its bodies. */
#ifndef HAL_CAN_H
#define HAL_CAN_H

#include <stdint.h>

typedef struct
{
    uint32_t id;            /* read by the driver, which gets the whole frame */
    uint16_t length;        /* read by the driver too */
    uint16_t data[8];       /* read back into gTrace */
    uint32_t timestamp;     /* never named, but the driver may read it */
} CanFrame_t;

extern void HAL_canSend(const CanFrame_t *frame);

#endif
