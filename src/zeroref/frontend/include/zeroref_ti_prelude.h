/* Included before every source file. Declares the TI compiler intrinsics that
   clang does not know and that an implicit declaration cannot stand in for. */
#ifndef ZR_TI_PRELUDE_H
#define ZR_TI_PRELUDE_H

/* The interrupt attribute, with or without arguments, is renamed in memory to
   these names of the same length, which then become the ISR annotation. This
   file must not spell that attribute out, or every source would be parsed twice. */
#define zrisrattr annotate("zeroref_interrupt")
#define zrisrargs(...) annotate("zeroref_interrupt")

#if defined(__TMS320C28XX_CLA__)
void __mdebugstop(void);
void __meallow(void);
void __medis(void);
float __mmaxf32(float, float);
float __mminf32(float, float);
#elif defined(__TMS320C28XX__)
void __eallow(void);
void __edis(void);
/* __byte and __byte_peripheral_32 return lvalues (C++ references in the TI
   documentation), so they are macros here. */
#define __byte(array, index) (((unsigned char *)(array))[(index)])
#define __byte_peripheral_32(address) (*(volatile __UINT32_TYPE__ *)(address))
#elif defined(__TI_ARM__)
__UINT32_TYPE__ __get_PRIMASK(void);
__UINT32_TYPE__ _disable_interrupts(void);
__UINT32_TYPE__ _enable_interrupts(void);
__UINT32_TYPE__ _disable_IRQ(void);
__UINT32_TYPE__ _enable_IRQ(void);
__UINT32_TYPE__ _set_interrupt_priority(__UINT32_TYPE__ priority);
#endif

#endif
