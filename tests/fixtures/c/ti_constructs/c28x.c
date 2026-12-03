/* Constructs that only the C28x compiler accepts. */
#include <stdint.h>

/* driverlib gives USB code 8-bit names for its 16-bit types. */
typedef uint16_t uint8_t;
typedef int16_t int8_t;

_Static_assert(__builtin_types_compatible_p(int16_t, int), "int16_t mirrors the TI runtime");
_Static_assert(__builtin_types_compatible_p(int32_t, long), "int32_t mirrors the TI runtime");

#define HWREGB(x) __byte((int16_t *)(x), 0)

void configure(uint16_t *registers, uint32_t address)
{
    __eallow();
    __byte((int16_t *)registers, 1) = 0x5U;
    HWREGB(registers) |= 0x1U;
    __byte_peripheral_32(address) = 0x10UL;
    __edis();
}
