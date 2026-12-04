#include "bms_types.h"
#include "hal_can.h"

#define DIAG_LENGTH 8U
#define DECLARE_COUNTER(name) uint16_t name##Count
#define SET_MODE(mode) (gMode = (mode))

static CanFrame_t sFrame;
static DiagEntry_t sDiag[DIAG_LENGTH];
static uint16_t sDiagHead;
uint16_t gRxCount, gRxErrors;       /* zr-expect: write-only-global(gRxErrors) */
uint16_t gDebugLevel;               /* zr-expect: write-only-global */
uint16_t gUnusedFlag;               /* zr-expect: unused-global */
uint16_t gTrace[8];                 /* zr-expect: write-only-global uncertain */
volatile uint16_t gTxBusy;          /* zr-expect: write-only-global manual */
uint16_t gMode;                     /* only written inside a macro use */
uint16_t gKeepMe;                   /* zeroref:keep */
uint16_t gTraceLevel;               /* zr-expect: write-only-global uncertain */
uint32_t gUptimeMs;                 /* incremented, which reads it */
DECLARE_COUNTER(gError);            /* zr-expect: unused-global uncertain */

void Comm_send(void)
{
    sFrame.id = 0x100U;
    sFrame.length = 2U;
    sFrame.data[0] = (uint16_t)PACK_SOC(&gPack);
    sFrame.data[1] = gPack.faults.all;
    gTxBusy = 1U;
    gTrace[0] = sFrame.data[0];
    HAL_canSend(&sFrame);
    gUptimeMs++;
#ifdef BMS_TRACE
    if (gTraceLevel > 1U)
    {
        gTrace[1] = 1U;
    }
#endif
}

void Comm_receive(uint16_t length)
{
    gDebugLevel = 2U;
    gTraceLevel = 1U;
    if (length == 0U)
    {
        gRxErrors = 1U;
        return;
    }
    gRxCount = gRxCount + length;
    SET_MODE(3U);
}

void Diag_log(uint16_t code, uint32_t tick)
{
    sDiag[sDiagHead].code = code;
    sDiag[sDiagHead].tick = tick;
    sDiagHead = (uint16_t)((sDiagHead + 1U) % DIAG_LENGTH);
}

uint16_t Diag_last(void)
{
    return sDiag[0].code;
}
