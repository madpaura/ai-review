#include "control.h"
#include "parser.h"

extern int main(void);
void Reset_Handler(void);
void TIM2_IRQHandler(void);

volatile int32_t g_measured;
static volatile int32_t g_output;
static volatile uint32_t g_pending;

__attribute__((section(".vectors"), used)) static void (*const vectors[])(void) = {
    (void (*)(void))0x20001000, Reset_Handler, TIM2_IRQHandler};

void Reset_Handler(void)
{
    main();
    for (;;) {
    }
}

void TIM2_IRQHandler(void)
{
    g_pending++;
    g_output = pid_step(1000, g_measured);
}

int main(void)
{
    char name[MAX_NAME];
    int32_t value = 0;
    if (parse_frame("gain=12", name, &value) == 0) {
        print_status(value + uart_dma_rx_buf[0]);
        print_table();
        g_pending--;
    }
    return 0;
}
