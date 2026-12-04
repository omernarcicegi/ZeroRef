#include "board.h"

#pragma DATA_SECTION(gIpcBuffer, "MSGRAM_CPU1_TO_CPU2")
uint16_t gIpcBuffer[16];            /* zr-expect: write-only-global manual */

#pragma RETAIN(gBuildId)
const uint16_t gBuildId = 0x0102U;  /* kept for the linker */

uint32_t gCalTable[4];              /* read by calib.asm */
uint16_t gStackMarker;              /* named in the linker command file */
volatile uint16_t gAdcReady;
volatile uint16_t gIsrSeen;         /* zr-expect: write-only-global manual */
uint16_t gDebugCounter;             /* read only in the Debug build */
uint16_t gTestHook;                 /* zr-expect: write-only-global uncertain */
uint16_t gLedState;
volatile Regs_t gRegs;
Word_t gWord;

static void taskFast(void)
{
}

static void taskSlow(void)
{
}

Task_t gTasks[] = { { taskFast, 1U, 3U }, { taskSlow, 10U, 1U } };
const uint16_t kTaskCount = sizeof(gTasks) / sizeof(gTasks[0]);

__interrupt void adcIsr(void)
{
    gAdcReady = 1U;
    gIsrSeen = 1U;
    gRegs.status = 0U;
}

static uint16_t headerCrcOffset(void)
{
    return (uint16_t)offsetof(Header_t, crc);
}

static uint16_t headerMagic(const Header_t *header)
{
    return header->magic;
}

int main(void)
{
    uint16_t task;
    Header_t header = { 0xA5A5U, 0U, 0U };

    Board_init();
    gIpcBuffer[0] = 1U;
    gTestHook = 0U;
    gRegs.control = 1U;
    gWord.lo = gRegs.control;
    gWord.hi = 0U;
    LED_ON();
#ifdef DEBUG
    gDebugCounter = gDebugCounter + 1U;
#endif
#ifdef UNIT_TEST
    if (gTestHook != 0U)
    {
        return 1;
    }
#endif
    while (gAdcReady == 0U)
    {
    }
    for (task = 0U; task < kTaskCount; task++)
    {
        if (gTasks[task].periodMs != 0U)
        {
            gTasks[task].run();
        }
    }
    return headerCrcOffset() + headerMagic(&header) + gWord.lo + sBoardRevision;
}
