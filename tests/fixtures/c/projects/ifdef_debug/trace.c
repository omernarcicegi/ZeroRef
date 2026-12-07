#include "types.h"
#include "trace.h"

/* Only the Debug configuration builds this file. */
int traceLevel(void)
{
    return gTraceLevel & traceMask();
}
