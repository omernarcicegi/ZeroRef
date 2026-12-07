#include "types.h"

faultCounters_t faultCounters = { 0, 0 };

void countFaults(void)
{
    if (faultCounters.overVoltage > 3U)
    {
        faultCounters.overVoltage = 0;
    }
    faultCounters.underVoltage++;
}

int main(void)
{
    countFaults();
    return 0;
}
