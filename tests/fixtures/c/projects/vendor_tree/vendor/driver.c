#include "driver.h"
#include "../app.h"

Driver_t drv;
int vendorUnused;

int Driver_read(void)
{
    /* Vendor code reads the member of the project, so the member is used. */
    return appState.level + drv.mode;
}
