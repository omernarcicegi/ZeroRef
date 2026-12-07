#ifndef TRACE_H
#define TRACE_H

extern int gTraceMask;

static inline int traceMask(void)
{
    return gTraceMask;
}

#endif
