#include "types.h"

myType_t cursorVar = { .a = 0 };
int gTraceLevel;
int gTraceMask;

int main(void)
{
#ifdef DEBUG
    return cursorVar.b;
#else
    return cursorVar.a;
#endif
}
