#include "control.h"
#include <stdio.h>

static int32_t integral;
static int32_t history[64];
static uint32_t head;
uint8_t uart_dma_rx_buf[2048];

/* Moving average over the last 64 samples. */
int32_t filter_sample(int32_t sample)
{
    int32_t sum = 0;
    history[head++ % 64] = sample;
    for (int i = 0; i < 64; i++) {
        sum += history[i];
    }
    return sum / 64;
}

/* Called from the 10 kHz timer interrupt. */
ITCM_CODE int32_t pid_step(int32_t target, int32_t measured)
{
    int32_t error = target - filter_sample(measured);
    integral += error;
    return (error * 12 + integral / 8) >> 4;
}

ITCM_CODE void print_table(void)
{
    volatile int32_t *const uart = (volatile int32_t *)0x40004404;
#define ROW(n) *uart = history[n]; *uart = history[n] * 3 + n; *uart = history[n] ^ 0x5a5a;
    ROW(0) ROW(1) ROW(2) ROW(3) ROW(4) ROW(5) ROW(6) ROW(7) ROW(8) ROW(9)
    ROW(10) ROW(11) ROW(12) ROW(13) ROW(14) ROW(15) ROW(16) ROW(17) ROW(18) ROW(19)
    ROW(20) ROW(21) ROW(22) ROW(23) ROW(24) ROW(25) ROW(26) ROW(27) ROW(28) ROW(29)
}

void print_status(int32_t value)
{
    char line[600];
    volatile int32_t *const uart = (volatile int32_t *)0x40004404;
    snprintf(line, sizeof(line), "status %ld", (long)value);
    *uart = line[0];
}
