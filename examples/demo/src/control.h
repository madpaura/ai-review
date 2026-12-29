#ifndef CONTROL_H
#define CONTROL_H
#include <stdint.h>
#define ITCM_CODE __attribute__((section(".itcm"), noinline))
int32_t pid_step(int32_t target, int32_t measured);
void print_status(int32_t value);
#endif
