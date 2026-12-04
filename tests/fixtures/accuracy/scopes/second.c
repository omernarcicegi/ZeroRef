#include "shared.h"

static uint16_t sLocalName;         /* same name as in first.c, read here */

static uint16_t globalCount(void)
{
    return count;
}

uint16_t Second_run(void)
{
    Counter_t counter = { 0U, 0U };
    static uint16_t count;          /* zr-expect: write-only-static */

    count = 1U;
    sLocalName = Counter_next(&counter);
    return (uint16_t)(sLocalName + counter.count + globalCount());
}

int main(void)
{
    return First_run() + Second_run();
}
