"""The same ten defects in small firmwares that do not use Zephyr: FreeRTOS, CMSIS-RTOS2 with ST's HAL, ThreadX, RT-Thread and bare metal.

The marks work as in zephyr_cases.py. `before` is the project before the change.
"""

BEFORE = """#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "board.h"
{include}

struct packet {{
	uint8_t *data;
	size_t len;
	uint8_t id;
}};

static volatile uint32_t rx_count;
static uint32_t seen;
static volatile uint8_t ready;
{objects}

void USART1_IRQHandler(void)
{{
	rx_count++;
	ready = 1;
}}

int store(const struct packet *p, uint8_t *out, size_t room)
{{
	if (p == NULL || p->len > room) {{
		return -1;
	}}
	memcpy(out, p->data, p->len);
	return 0;
}}

int send(const uint8_t *data, size_t len)
{{
	{lock}
	uart_write(data, len);
	{unlock}
	return 0;
}}

static void worker{args}
{{
	for (;;) {{
		if (ready) {{
			ready = 0;
			seen++;
		}}
		{sleep}
	}}
}}

int main(void)
{{
	board_init();
	{start}
	for (;;) {{
	}}
}}
"""

AFTER = [
    ("static volatile uint8_t ready;", "static uint8_t ready; @1@"),
    ("""	rx_count++;
	ready = 1;
""", """	rx_count++;
	ready = 1;
	{wait} @2@
	{no_wait} @ok@
"""),
    ("""	if (p == NULL || p->len > room) {{
		return -1;
	}}
	memcpy(out, p->data, p->len);
""", """	memcpy(out, p->data, p->len); @3@
"""),
    ("""	{lock}
	uart_write(data, len);
	{unlock}
	return 0;
}}
""", """	{lock}
	if (len == 0) {{
		return -1; @4@
	}}
	uart_write(data, len);
	{unlock}
	return 0;
}}

int send_all(const uint8_t *data, size_t len)
{{
	{lock}
	if (uart_write(data, len) < 0) {{
		{unlock}
	}}
	{unlock} @5@
	return 0;
}}

int send_fine(const uint8_t *data, size_t len)
{{
	{lock}
	if (len == 0) {{
		{unlock}
		return -1; @ok@
	}}
	uart_write(data, len);
	{unlock} @ok@
	return 0;
}}

struct packet *packet_new(size_t len)
{{
	struct packet *p = {alloc}(sizeof(*p));

	p->len = len; @6@
	return p;
}}

int packet_echo(const uint8_t *data, size_t len)
{{
	uint8_t *copy = {alloc}(len);

	if (copy == NULL) {{
		return -1;
	}}
	memcpy(copy, data, len); @ok@
	if (len < 4) {{
		return -2; @7@
	}}
	send(copy, len);
	{free}(copy);
	return copy[0]; @8@
}}
"""),
    ("""			ready = 0;
			seen++;
""", """			ready = 0;
			seen++;
			rx_count -= 1; @9@
			{enter}
			rx_count -= 1; @ok@
			{exit}
			{enter}
			{sleep} @10@
			{exit}
"""),
]

WANT = {
    1: (r"attribute-removed|data-races|clang-tidy.*volatile", "`volatile` removed from a flag that an interrupt sets"),
    2: (r"isr-blocking", "interrupt handler waits"),
    3: (r"check-removed", "check for NULL and for the length removed"),
    4: (r"lock-not-released", "returns with the lock held"),
    5: (r"released-twice", "unlocks twice"),
    6: (r"unchecked-allocation|nullPointer", "allocation used without a check"),
    7: (r"leak", "early return leaks memory"),
    8: (r"use-after-free|deallocuse|NewDelete|Malloc", "reads memory after it was freed"),
    9: (r"data-races", "counter of an interrupt changed without protection"),
    10: (r"sleep-with-lock", "sleeps with interrupts off"),
}

SYSTEMS = {
    "FreeRTOS": {
        "include": '#include "FreeRTOS.h"\n#include "task.h"\n#include "semphr.h"\n#include "queue.h"', "objects": "static SemaphoreHandle_t bus;\nstatic QueueHandle_t jobs;",
        "lock": "xSemaphoreTake(bus, portMAX_DELAY);", "unlock": "xSemaphoreGive(bus);", "args": "(void *arg)", "sleep": "vTaskDelay(10);",
        "start": 'bus = xSemaphoreCreateMutex();\n\txTaskCreate(worker, "worker", 256, NULL, 2, NULL);\n\tvTaskStartScheduler();', "wait": "xQueueSend(jobs, &seen, portMAX_DELAY);", "no_wait": "xQueueSendFromISR(jobs, &seen, NULL);",
        "alloc": "pvPortMalloc", "free": "vPortFree", "enter": "taskENTER_CRITICAL();", "exit": "taskEXIT_CRITICAL();"},
    "CMSIS-RTOS2": {
        "include": '#include "cmsis_os2.h"\n#include "stm32h7xx_hal.h"', "objects": "static osMutexId_t bus;\nstatic osMessageQueueId_t jobs;",
        "lock": "osMutexAcquire(bus, osWaitForever);", "unlock": "osMutexRelease(bus);", "args": "(void *arg)", "sleep": "osDelay(10);",
        "start": "osKernelInitialize();\n\tosThreadNew(worker, NULL, NULL);\n\tosKernelStart();", "wait": "osMessageQueuePut(jobs, (void *)&seen, 0, osWaitForever);", "no_wait": "osMessageQueuePut(jobs, (void *)&seen, 0, 0);",
        "alloc": "malloc", "free": "free", "enter": "__disable_irq();", "exit": "__enable_irq();"},
    "ThreadX": {
        "include": '#include "tx_api.h"', "objects": "static TX_MUTEX bus;\nstatic TX_QUEUE jobs;\nstatic TX_THREAD thread;\nstatic uint8_t stack[1024];\nstatic UINT old;",
        "lock": "tx_mutex_get(&bus, TX_WAIT_FOREVER);", "unlock": "tx_mutex_put(&bus);", "args": "(ULONG arg)", "sleep": "tx_thread_sleep(10);",
        "start": 'tx_thread_create(&thread, "worker", worker, 0, stack, sizeof(stack), 5, 5, TX_NO_TIME_SLICE, TX_AUTO_START);', "wait": "tx_queue_send(&jobs, &seen, TX_WAIT_FOREVER);", "no_wait": "tx_queue_send(&jobs, &seen, TX_NO_WAIT);",
        "alloc": "malloc", "free": "free", "enter": "old = tx_interrupt_control(TX_INT_DISABLE);", "exit": "tx_interrupt_control(old);"},
    "RT-Thread": {
        "include": "#include <rtthread.h>", "objects": "static rt_mutex_t bus;\nstatic rt_sem_t jobs;\nstatic rt_base_t level;",
        "lock": "rt_mutex_take(bus, RT_WAITING_FOREVER);", "unlock": "rt_mutex_release(bus);", "args": "(void *arg)", "sleep": "rt_thread_mdelay(10);",
        "start": 'rt_thread_startup(rt_thread_create("worker", worker, RT_NULL, 1024, 10, 10));', "wait": "rt_sem_take(jobs, RT_WAITING_FOREVER);", "no_wait": "rt_sem_take(jobs, 0);",
        "alloc": "rt_malloc", "free": "rt_free", "enter": "level = rt_hw_interrupt_disable();", "exit": "rt_hw_interrupt_enable(level);"},
    "bare metal": {
        "include": '#include "stm32f4xx_hal.h"', "objects": "static uint32_t saved;",
        "lock": "saved = __get_PRIMASK();\n\t__disable_irq();", "unlock": "__set_PRIMASK(saved);", "args": "(void)", "sleep": "HAL_Delay(10);",
        "start": "worker();", "wait": "HAL_Delay(1);", "no_wait": "__NOP();",
        "alloc": "malloc", "free": "free", "enter": "__disable_irq();", "exit": "__enable_irq();"},
}

GROUPS = {}
for name, words in SYSTEMS.items():
    path = "src/app.c"
    GROUPS[name] = {"title": "app: echo packets", "before": {path: BEFORE.format(**words)}, "steps": [(path, a.format(**words), b.format(**words)) for a, b in AFTER], "want": dict(WANT)}
del GROUPS["bare metal"]["want"][5]  # restoring PRIMASK twice does no harm
