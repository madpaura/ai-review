#ifndef CONTROL_H
#define CONTROL_H
#include <stdint.h>
#define ITCM_CODE __attribute__((section(".itcm"), noinline))
extern uint8_t uart_dma_rx_buf[2048];
int32_t filter_sample(int32_t sample);
int32_t pid_step(int32_t target, int32_t measured);
void print_table(void);
void print_status(int32_t value);
#endif
