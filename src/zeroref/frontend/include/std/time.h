#ifndef ZR_TIME_H
#define ZR_TIME_H
#include <stddef.h>
typedef unsigned long clock_t;
typedef unsigned long time_t;
/* Parsing needs only a constant here, not the device clock rate. */
#define CLOCKS_PER_SEC 1000000UL
struct tm { int tm_sec; int tm_min; int tm_hour; int tm_mday; int tm_mon; int tm_year; int tm_wday; int tm_yday; int tm_isdst; };
clock_t clock(void); time_t time(time_t *timer); double difftime(time_t later, time_t earlier); time_t mktime(struct tm *tp);
size_t strftime(char *out, size_t size, const char *format, const struct tm *tp);
struct tm *gmtime(const time_t *timer); struct tm *localtime(const time_t *timer);
char *asctime(const struct tm *tp); char *ctime(const time_t *timer);
#endif
