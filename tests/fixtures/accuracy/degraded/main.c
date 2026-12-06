#include "types.h"

faultCounters_t faultCounters = { 0, 0, 0 };
Status_t gStatus;
int gScale;  /* zr-unevaluated: write-only-global lost-use */
int gOut;

static void countFaults(void)
{
    if (faultCounters.overVoltage > 3U)
    {
        faultCounters.overVoltage = 0;
    }
    faultCounters.underVoltage++;
}

static void updateStatus(void)
{
    gStatus.level = 2;
    gStatus.stale = 3;
    if (gStatus.mode == 1)
    {
        /* BOARD_LIMIT is unknown too, so clang drops this statement. */
        gOut = gStatus.level * gScale * BOARD_LIMIT;
    }
}

int main(void)
{
    gStatus.mode = 1;
    gScale = 4;
    countFaults();
    updateStatus();
    return gOut;
}
