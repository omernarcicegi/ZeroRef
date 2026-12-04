/* TI C2000 constructs: pragmas, interrupts, assembly, linker files, two builds. */
#ifndef BOARD_H
#define BOARD_H

#include <stdint.h>
#include <stddef.h>

#define LED_ON() (gLedState = 1U)

typedef struct
{
    uint16_t control;
    uint16_t status;        /* zr-expect: write-only-member manual */
} Regs_t;

typedef struct
{
    void (*run)(void);
    uint16_t periodMs;
    uint16_t priority;      /* zr-expect: write-only-member manual */
} Task_t;

typedef struct
{
    uint16_t magic;
    uint16_t length;        /* zr-expect: write-only-member manual */
    uint16_t crc;           /* only its offset is taken */
} Header_t;

typedef struct
{
    uint16_t lo;
    uint16_t hi;            /* zr-expect: write-only-member */
} Word_t;

/* One copy per translation unit that includes the header; main.c reads it. */
static uint16_t sBoardRevision = 2U;

extern uint16_t gLedState;
extern volatile Regs_t gRegs;

void Board_init(void);

#endif
