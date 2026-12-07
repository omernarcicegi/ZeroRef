/* Flag and message records that code reads whole, without naming each member. */
#ifndef MESSAGES_H
#define MESSAGES_H

#include <stdint.h>

/* Bits set one at a time, then read as one word. */
typedef union
{
    uint16_t all;
    struct
    {
        uint16_t ready : 1;     /* read back through all */
        uint16_t fault : 1;     /* never named, but read through all */
        uint16_t rsvd : 14;
    } bit;
} StatusFlags_t;

/* Cleared as one word, then tested bit by bit. */
typedef union
{
    uint16_t all;               /* read back through enable */
    struct
    {
        uint16_t enable : 1;
        uint16_t mode : 3;      /* zr-expect: unused-member manual */
        uint16_t rsvd : 12;
    } bit;
} ControlFlags_t;

/* The bytes of one word; only the high byte is read. */
typedef union
{
    uint16_t word;              /* never named, but shares the bits read as high */
    struct
    {
        uint16_t low : 8;       /* zr-expect: write-only-member manual */
        uint16_t high : 8;
    };
} Halves_t;

/* Handed to a driver whose body is not analyzed, which reads every member. */
typedef struct
{
    uint16_t id;
    uint16_t length;
    uint16_t sequence;          /* never named, but the driver may read it */
    uint16_t payload[4];
} Message_t;

/* Copied as a value, which reads every member. */
typedef struct
{
    int16_t value;
    uint16_t quality;           /* never named, but every copy reads it */
} Sample_t;

typedef struct
{
    Sample_t current;
    uint16_t count;
} History_t;

/* Its address goes to a function whose body reads one member. */
typedef struct
{
    uint16_t kind;              /* zr-expect: write-only-member */
    uint16_t crc;
    uint16_t flags;             /* zr-expect: unused-member */
} Packet_t;

extern void Driver_send(const Message_t *message);
Sample_t Sensor_latest(void);

#endif
