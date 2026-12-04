/* A battery management application: the declarations every source shares. */
#ifndef BMS_TYPES_H
#define BMS_TYPES_H

#include <stdint.h>
#include <stddef.h>

#define NUM_CELLS 4U
#define PACK_SOC(pack) ((pack)->soc)
/* Never expanded, so the member it names stays unused. The macro itself is
   dead code: label it once ZeroRef has a rule for macros. */
#define PACK_HEATER(pack) ((pack)->heaterOn)

typedef struct
{
    float voltage;
    float temperature;
    float resistance;       /* zr-expect: write-only-member */
    uint16_t balancing;     /* its address is taken */
    uint16_t spare;         /* zr-expect: unused-member */
    uint16_t reserved;      /* kept by the default keep names */
} Cell_t;

typedef union
{
    uint16_t all;
    struct
    {
        uint16_t overVoltage : 1;
        uint16_t underVoltage : 1;
        uint16_t overTemp : 1;      /* zr-expect: write-only-member uncertain */
        uint16_t shortCircuit : 1;  /* zr-expect: unused-member manual */
        uint16_t rsvd : 12;
    } bit;
} Faults_t;

typedef struct
{
    Cell_t *cells;
    float packVoltage;      /* zr-expect: write-only-member */
    float soc;              /* read through PACK_SOC */
    float soh;              /* zr-expect: write-only-member */
    uint16_t heaterOn;      /* zr-expect: unused-member */
    Faults_t faults;
    uint32_t cycleCount;    /* incremented, which reads it */
} Pack_t;

typedef struct
{
    float overVoltage;
    float underVoltage;
    float overTemp;         /* zr-expect: write-only-member */
    uint16_t delayMs;       /* zr-expect: unused-member */
} Limits_t;

typedef struct
{
    Limits_t limits;
    uint16_t canBitrate;    /* zr-expect: write-only-member */
    uint16_t sleepTimeout;
} Config_t;

typedef struct
{
    uint16_t channel;
    uint16_t gain;
    uint16_t offset;        /* zr-expect: write-only-member manual */
} AdcCal_t;

typedef struct
{
    uint16_t code;
    uint16_t id;            /* zr-expect: unused-member */
    uint32_t tick;          /* zr-expect: write-only-member */
} DiagEntry_t;

extern Pack_t gPack;
extern Cell_t gCells[NUM_CELLS];
extern const Config_t kConfig;
extern uint16_t gRxCount;
/* Defined in a library that is not part of the workspace. */
extern uint16_t gBootReason;

void Cell_update(uint16_t index, float voltage, float temperature);
void Cell_balance(uint16_t index);
float Cell_maxVoltage(void);
void Pack_update(void);
uint16_t Pack_adcScale(uint16_t index);
uint16_t Pack_sleepTimeout(void);
void Comm_send(void);
void Comm_receive(uint16_t length);
void Diag_log(uint16_t code, uint32_t tick);
uint16_t Diag_last(void);

#endif
