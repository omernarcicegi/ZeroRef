#include <string.h>
#include "shared.h"

/* Message RAM: the C28x writes the input and reads the output of the CLA. */
#pragma DATA_SECTION(gClaIn, "CpuToCla1MsgRAM")
float gClaIn;
#pragma DATA_SECTION(gClaOut, "Cla1ToCpuMsgRAM")
float gClaOut;
#pragma DATA_SECTION(gClaScratch, "Cla1ToCpuMsgRAM")
float gClaScratch;                          /* zr-expect: write-only-global manual */

uint16_t gNeverUsed;                        /* zr-expect: unused-global */
static uint16_t sTarget;                    /* its address is taken */
uint16_t *const kTargetPointer = &sTarget;  /* zr-expect: unused-global */
Settings_t gSettings;

int main(void)
{
    gClaIn = 1.0f;
    gLibMode = 2U;
    memset(&gSettings, 0, sizeof gSettings);
    gSettings.mode = 1U;
    return (int)gClaOut;
}
