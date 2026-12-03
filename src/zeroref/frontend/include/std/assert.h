#ifndef ZR_ASSERT_H
#define ZR_ASSERT_H
#ifdef NDEBUG
#define assert(expr) ((void)0)
#else
void __zr_assert_fail(const char *expr, const char *file, int line);
#define assert(expr) ((expr) ? (void)0 : __zr_assert_fail(#expr, __FILE__, __LINE__))
#endif
#endif
