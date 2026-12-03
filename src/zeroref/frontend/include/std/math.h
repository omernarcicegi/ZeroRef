#ifndef ZR_MATH_H
#define ZR_MATH_H
#define M_PI 3.14159265358979323846
#define HUGE_VAL __builtin_huge_val()
#define INFINITY __builtin_inff()
#define NAN __builtin_nanf("")
double sin(double); double cos(double); double tan(double); double asin(double); double acos(double); double atan(double); double atan2(double, double);
double sinh(double); double cosh(double); double tanh(double); double exp(double); double log(double); double log10(double); double pow(double, double);
double sqrt(double); double ceil(double); double floor(double); double fabs(double); double fmod(double, double); double ldexp(double, int); double frexp(double, int *); double modf(double, double *);
float sinf(float); float cosf(float); float tanf(float); float asinf(float); float acosf(float); float atanf(float); float atan2f(float, float);
float expf(float); float logf(float); float log10f(float); float powf(float, float); float sqrtf(float); float ceilf(float); float floorf(float); float fabsf(float); float fmodf(float, float);
#endif
