/* TI compiler extensions that every C2000 core accepts. */
#include <stdint.h>
#include "isr_forms.h"

#pragma DATA_SECTION(sharedBuffer, "ramgs0")
uint16_t sharedBuffer[4];

#pragma CODE_SECTION(copyBuffer, ".TI.ramfunc")
#pragma RETAIN(copyBuffer)
void copyBuffer(void)
{
    sharedBuffer[0] = sharedBuffer[1];
}

__attribute__((ramfunc)) void runFromRam(void)
{
    asm(" NOP");
}

interrupt void isrKeyword(void)
{
}

__interrupt void isrUnderscore(void)
{
}

__attribute__((interrupt)) void taskAttribute(void)
{
}

__attribute__((interrupt("background"))) void taskBackground(void)
{
}

void afterIsrForms(void)
{
}

void returnsValueFromVoid(void)
{
    return 0;
}

extern cregister volatile unsigned int IER;
extern __cregister volatile unsigned int IFR;

main(void)
{
    asm(" EALLOW");
    undeclaredIntrinsic();
    return 0;
}
