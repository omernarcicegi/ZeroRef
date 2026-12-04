        .global _gCalTable
        .text
_calibrate:
        MOVL    XAR4, #_gCalTable
        LRETR
