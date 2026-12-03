/* Constructs that only the Arm compiler for the CM core accepts. */
#include <stdint.h>

_Static_assert(__builtin_types_compatible_p(uint8_t, unsigned char), "the CM core has 8-bit types");

uint32_t enterCritical(void)
{
    uint32_t mask = __get_PRIMASK();
    _disable_interrupts();
    return mask;
}
