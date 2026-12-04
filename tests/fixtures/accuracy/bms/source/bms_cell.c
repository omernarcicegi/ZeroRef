#include "bms_types.h"

Cell_t gCells[NUM_CELLS];
static uint16_t sLastIndex;         /* zr-expect: write-only-static */

void Cell_update(uint16_t index, float voltage, float temperature)
{
    Cell_t *cell = &gCells[index];

    cell->voltage = voltage;
    cell->temperature = temperature;
    cell->resistance = voltage / 10.0f;
    sLastIndex = index;
}

static void Cell_toggle(uint16_t *flag)
{
    *flag ^= 1U;
}

void Cell_balance(uint16_t index)
{
    Cell_toggle(&gCells[index].balancing);
}

float Cell_maxVoltage(void)
{
    float max = 0.0f;
    uint16_t i;

    for (i = 0U; i < NUM_CELLS; i++)
    {
        if (gCells[i].voltage > max)
        {
            max = gCells[i].voltage;
        }
    }
    return max;
}
