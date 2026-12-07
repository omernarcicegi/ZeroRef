#include "messages.h"

StatusFlags_t gStatus;
ControlFlags_t gControl;
Halves_t gHalves;
Message_t gOutbox;
Sample_t gSample;
History_t gHistory;
Packet_t gPacket;

static uint16_t statusWord(void)
{
    gStatus.bit.ready = 1U;
    return gStatus.all;
}

static uint16_t isEnabled(void)
{
    gControl.all = 0U;
    return gControl.bit.enable;
}

static uint16_t highByte(uint16_t raw)
{
    gHalves.low = raw;
    return gHalves.high;
}

static void sendStatus(void)
{
    gOutbox.id = 0x101U;
    gOutbox.length = 1U;
    gOutbox.payload[0] = statusWord();
    Driver_send(&gOutbox);
}

static Sample_t copyOf(const Sample_t *sample)
{
    return *sample;
}

Sample_t Sensor_latest(void)
{
    return copyOf(&gSample);
}

static int16_t change(int16_t value)
{
    Sample_t previous = gHistory.current;

    gSample.value = value;
    gHistory.current = Sensor_latest();
    gHistory.count++;
    return (int16_t)(value - previous.value);
}

static uint16_t checksum(const Packet_t *packet)
{
    return packet->crc;
}

static uint16_t sealPacket(void)
{
    gPacket.kind = 1U;
    gPacket.crc = 0x55U;
    return checksum(&gPacket);
}

int main(void)
{
    sendStatus();
    return (int)change(5) + (int)isEnabled() + (int)highByte(3U) + (int)sealPacket();
}
