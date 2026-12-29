#include "control.h"

static int32_t integral;

/* Called from the 10 kHz timer interrupt. */
ITCM_CODE int32_t pid_step(int32_t target, int32_t measured)
{
    int32_t error = target - measured;
    integral += error;
    return (error * 12 + integral / 8) >> 4;
}

void print_status(int32_t value)
{
    volatile int32_t *const uart = (volatile int32_t *)0x40004404;
    *uart = value;
}
