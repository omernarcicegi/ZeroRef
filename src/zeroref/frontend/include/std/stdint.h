#ifndef ZR_STDINT_H
#define ZR_STDINT_H
/* The type spellings mirror the TI runtime headers. driverlib redefines some of
   these names (typedef uint16_t uint8_t;), which only compiles when both
   definitions name the same type. */
#if defined(__TMS320C28XX__)
/* C28x: char and int are 16 bits wide; there are no 8-bit types. */
typedef int int16_t; typedef unsigned int uint16_t;
typedef long int32_t; typedef unsigned long uint32_t;
typedef long long int64_t; typedef unsigned long long uint64_t;
typedef int int_least8_t; typedef unsigned int uint_least8_t;
typedef long intptr_t; typedef unsigned long uintptr_t;
#elif defined(__TMS320C28XX_CLA__)
/* CLA: short is 16 bits, int and long are 32 bits; there are no 8-bit types. */
typedef short int16_t; typedef unsigned short uint16_t;
typedef long int32_t; typedef unsigned long uint32_t;
typedef long long int64_t; typedef unsigned long long uint64_t;
typedef short int_least8_t; typedef unsigned short uint_least8_t;
typedef long intptr_t; typedef unsigned long uintptr_t;
#else
typedef __INT8_TYPE__ int8_t; typedef __UINT8_TYPE__ uint8_t;
typedef __INT16_TYPE__ int16_t; typedef __UINT16_TYPE__ uint16_t;
typedef __INT32_TYPE__ int32_t; typedef __UINT32_TYPE__ uint32_t;
typedef __INT64_TYPE__ int64_t; typedef __UINT64_TYPE__ uint64_t;
typedef int8_t int_least8_t; typedef uint8_t uint_least8_t;
typedef __INTPTR_TYPE__ intptr_t; typedef __UINTPTR_TYPE__ uintptr_t;
#define INT8_MAX 127
#define INT8_MIN (-128)
#define UINT8_MAX 255
#endif
typedef int16_t int_least16_t; typedef uint16_t uint_least16_t;
typedef int32_t int_least32_t; typedef uint32_t uint_least32_t;
typedef int64_t int_least64_t; typedef uint64_t uint_least64_t;
typedef int16_t int_fast8_t; typedef uint16_t uint_fast8_t;
typedef int16_t int_fast16_t; typedef uint16_t uint_fast16_t;
typedef int32_t int_fast32_t; typedef uint32_t uint_fast32_t;
typedef int64_t int_fast64_t; typedef uint64_t uint_fast64_t;
typedef long long intmax_t; typedef unsigned long long uintmax_t;
#define INT16_MAX 32767
#define INT16_MIN (-32767-1)
#define UINT16_MAX 65535U
#define INT32_MAX 2147483647L
#define INT32_MIN (-2147483647L-1)
#define UINT32_MAX 4294967295UL
#define INT64_MAX 9223372036854775807LL
#define INT64_MIN (-9223372036854775807LL-1)
#define UINT64_MAX 18446744073709551615ULL
#define SIZE_MAX __SIZE_MAX__
#define INT16_C(x) (x)
#define UINT16_C(x) (x ## U)
#define INT32_C(x) (x ## L)
#define UINT32_C(x) (x ## UL)
#define INT64_C(x) (x ## LL)
#define UINT64_C(x) (x ## ULL)
#endif
