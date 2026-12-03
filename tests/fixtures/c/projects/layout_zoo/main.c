/* Records whose layout other code may rely on. Each has a member that is never used. */

typedef struct { int used; int spareVolatile; } Regs_t;
volatile Regs_t regs;

typedef union { int used; long spareUnion; } Word_t;
Word_t word;

typedef struct { int used : 4; int spareBits : 4; } Bits_t;
Bits_t bits;

typedef struct { int used; int spareSection; } Msg_t;
#pragma DATA_SECTION(msg, "MSGRAM_CPU1_TO_CPU2")
Msg_t msg;

typedef struct { int used; int spareCast; } Frame_t;
Frame_t frame;

int main(void)
{
    const int *raw = (const int *)&frame;
    return regs.used + word.used + bits.used + msg.used + frame.used + *raw;
}
