/* Every runtime header that ZeroRef ships in place of the TI runtime headers. */
#include <assert.h>
#include <ctype.h>
#include <file.h>
#include <float.h>
#include <limits.h>
#include <math.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef struct
{
    int16_t first;
    int32_t second;
} pair_t;

static int format(char *out, size_t size, const char *pattern, ...)
{
    va_list arguments;
    va_start(arguments, pattern);
    int written = vsnprintf(out, size, pattern, arguments);
    va_end(arguments);
    return written;
}

bool useStandardLibrary(char *out)
{
    pair_t pair;
    memset(&pair, 0, sizeof(pair));
    assert(offsetof(pair_t, second) > 0U);
    float limit = FLT_MAX;
    int16_t smallest = INT16_MIN;
    uint32_t largest = UINT32_MAX;
    srand((unsigned int)time(NULL));
    return format(out, 8U, "%d", INT_MAX) > 0 && isdigit(out[0]) && sqrtf(limit) > 0.0f
        && abs(smallest) > 0 && largest > 0U && out != NULL && CHAR_BIT > 0;
}

static int deviceOpen(const char *path, unsigned flags, int handle) { return (flags & O_WRONLY) ? handle : -1; }
static int deviceClose(int handle) { return handle; }
static int deviceRead(int handle, char *buffer, unsigned count) { return handle + buffer[0] + (int)count; }
static int deviceWrite(int handle, const char *buffer, unsigned count) { return handle + buffer[0] + (int)count; }
/* The TI runtime declares device seek functions both with fpos_t and with off_t. */
fpos_t deviceSeek(int handle, fpos_t offset, int origin);
off_t deviceSeek(int handle, off_t offset, int origin) { return offset + handle + origin; }
static int deviceUnlink(const char *path) { return path != NULL; }
static int deviceRename(const char *from, const char *to) { return from != to; }

bool redirectOutput(void)
{
    add_device("uart", _SSA, deviceOpen, deviceClose, deviceRead, deviceWrite, deviceSeek,
               deviceUnlink, deviceRename);
    FILE *uart = fopen("uart:", "w");
    fputs("ready", uart);
    fclose(uart);
    clock_t started = clock();
    return freopen("uart:", "w", stdout) != NULL && started >= 0;
}
