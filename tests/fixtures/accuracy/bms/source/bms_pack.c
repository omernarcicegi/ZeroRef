#include "bms_types.h"

Pack_t gPack;
const Config_t kConfig = { { 4.2f, 2.8f, 60.0f }, 500U, 30U };
/* Brace elision: the elements fill the members in order. */
const AdcCal_t kAdcCal[2] = { 1U, 2U, 3U, 4U, 5U, 6U };
uint16_t i;                         /* zr-expect: unused-global */

void Pack_update(void)
{
    float sum = 0.0f;
    float temperature = 0.0f;
    uint16_t i;

    gPack.cells = gCells;
    for (i = 0U; i < NUM_CELLS; i++)
    {
        sum += gPack.cells[i].voltage;
        temperature += gCells[i].temperature;
    }
    gPack.packVoltage = sum;
    gPack.soc = (sum - kConfig.limits.underVoltage) * 100.0f;
    gPack.soh = 100.0f;
    gPack.cycleCount++;
    if (sum > kConfig.limits.overVoltage * NUM_CELLS)
    {
        gPack.faults.bit.overVoltage = 1U;
    }
    if (sum < kConfig.limits.underVoltage)
    {
        gPack.faults.bit.underVoltage = 1U;
    }
    if (temperature > 240.0f)
    {
        gPack.faults.bit.overTemp = 1U;
    }
    if (gPack.faults.bit.overVoltage || gPack.faults.bit.underVoltage)
    {
        gPack.faults.all = 0U;
    }
}

uint16_t Pack_adcScale(uint16_t index)
{
    return kAdcCal[index].channel * kAdcCal[index].gain;
}

uint16_t Pack_sleepTimeout(void)
{
    return kConfig.sleepTimeout;
}
