/* Records whose layout other code may rely on. Each has a member that is never used. */
/* Reading another member of a union, or casting the address of a record to another */
/* type, would read the spare member too: the union is only written, and the record */
/* is reached from other bytes instead. */

typedef struct { int used; int spareVolatile; } Regs_t;
volatile Regs_t regs;

typedef union { int written; long spareUnion; } Word_t;
Word_t word;
static void clearWord(Word_t *target) { target->written = 0; }

typedef struct { int used : 4; int spareBits : 4; } Bits_t;
Bits_t bits;

typedef struct { int used; int spareSection; } Msg_t;
#pragma DATA_SECTION(msg, "MSGRAM_CPU1_TO_CPU2")
Msg_t msg;

typedef struct { int used; int spareCast; } Frame_t;
int buffer[2];

int main(void)
{
    const Frame_t *frame = (const Frame_t *)buffer;
    clearWord(&word);
    return regs.used + bits.used + msg.used + frame->used;
}
