#include "bms_types.h"
#include "drv_timer.h"

static Timer_t sTimer;
static uint16_t sCalls;

static void Main_count(void)
{
    static uint16_t sEntered;       /* zr-expect: write-only-static */

    sEntered = 1U;
    sCalls += 1U;
}

int main(void)
{
    uint16_t index;

    Timer_start(&sTimer);
    for (index = 0U; index < NUM_CELLS; index++)
    {
        Cell_update(index, 3.7f, 25.0f);
        Cell_balance(index);
    }
    Pack_update();
    Comm_send();
    Comm_receive(gBootReason);
    Diag_log(1U, 10U);
    Main_count();
    return (int)Cell_maxVoltage() + Diag_last() + gRxCount + Pack_adcScale(1U)
        + Pack_sleepTimeout();
}
