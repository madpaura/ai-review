"""The data race and DMA checks, on small firmware sources."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "analyzer"))
from review_analyzer.common import Ctx  # noqa: E402
from review_analyzer.dma import dma_safety  # noqa: E402
from review_analyzer.races import data_races  # noqa: E402

M7 = {"data_cache": "on"}


@pytest.fixture
def check(tmp_path):
    def go(source, tool=data_races, changed=None, name="main.c", more=None, **cfg):
        for n, text in {name: source, **(more or {})}.items():
            (tmp_path / n).write_text(text)
        ctx = Ctx(tmp_path, {"firmware": cfg}, changed or {name: [[1, 9999]]})
        ctx.note = tool(ctx)
        ctx.rules = sorted(f.rule for f in ctx.findings)
        return ctx
    return go


COUNT = """
static volatile uint32_t count;
static volatile uint8_t ready;
void lock(void) { __disable_irq(); }
void unlock(void) { __enable_irq(); }
void USART1_IRQHandler(void) { count++; ready = 1; }
int main(void) {
    count = 0;
    while (1) {
        if (ready) { ready = 0; }
        %s
    }
}
"""


@pytest.mark.parametrize("body,rules", [
    ("count--;", ["lost-update"]),
    ("count = count - 1;", ["lost-update"]),
    ("count -= 2;", ["lost-update"]),
    ("uint32_t n = count; count = 0;", ["lost-update"]),
    ("__disable_irq(); count--; __enable_irq();", []),
    ("__disable_irq(); __enable_irq(); count--;", ["lost-update"]),
    ("lock(); count--; unlock();", []),
    ("lock(); if (ready) { unlock(); continue; } count--; unlock();", []),
    ("if (ready) { lock(); } count--;", ["lost-update"]),
    ("uint32_t m = __get_PRIMASK(); __set_PRIMASK(1); count--; __set_PRIMASK(m);", []),
    ("uint32_t m = __get_PRIMASK(); __set_PRIMASK(1); __set_PRIMASK(m); count--;", ["lost-update"]),
    ('__asm volatile("cpsid i"); count--; __asm volatile("cpsie i");', []),
    ("USART1->CR1 &= ~USART_CR1_RXNEIE; count--; USART1->CR1 |= USART_CR1_RXNEIE;", []),
    ("xSemaphoreTake(m, 10); count--; xSemaphoreGive(m);", ["lost-update"]),
    ("use(count);", []),
    ("uint32_t count = 3; count--;", []),
])
def test_interrupt_and_main_loop(check, body, rules):
    assert check(COUNT % body).rules == rules


def test_a_finding_says_where_and_how_to_fix(check):
    f = check(COUNT % "xSemaphoreTake(m, 10); count--; xSemaphoreGive(m);").findings[0]
    assert f.path == "main.c" and f.line == 11 and f.severity == "high"
    assert "USART1_IRQHandler" in f.message and "mutex" in f.message and "__set_PRIMASK(saved);" in f.fix


def test_only_races_that_the_change_touches(check):
    assert check(COUNT % "count--;", changed={"main.c": [[8, 8]]}).rules == []
    assert check(COUNT % "count--;", changed={"main.c": [[6, 6]]}).findings[0].line == 6  # the change was in the interrupt


def test_library_code_shared_through_a_pointer(check):
    ring = "typedef struct { volatile int used; int head; } ring_t;\nvoid ring_put(ring_t *r) { r->used++; }\nvoid ring_get(ring_t *r) { r->used--; }\n"
    use = '#include "ring.h"\nstatic ring_t rx;\nstatic ring_t other;\nvoid UART_IRQHandler(void) { ring_put(&rx); }\nint main(void) { while (1) { %s } }\n'
    r = check(use % "ring_get(&rx);", more={"ring.c": ring})
    assert r.rules == ["lost-update"] and r.findings[0].data["variable"] == "rx.used" and r.findings[0].path == "main.c"
    assert check(use % "ring_get(&other);", more={"ring.c": ring}).rules == []
    assert check(use % "__disable_irq(); ring_get(&rx); __enable_irq();", more={"ring.c": ring}).rules == []


def test_local_pointers(check):
    src = "typedef struct node { struct node *next; volatile int n; } node;\nstatic node *head; static node box;\nvoid T_IRQHandler(void) { head = 0; box.n++; }\nint main(void) { while (1) { %s } }"
    assert check(src % "for (node *p = head; p; p = p->next) { }").rules == []
    got = check(src % "node *p = &box; p->n--;")
    assert got.rules == ["lost-update"] and got.findings[0].data["variable"] == "box.n"


def test_wide_values_and_waiting_loops(check):
    src = "%s uint64_t ticks; %s int done;\nvoid SysTick_Handler(void) { ticks += 1; done = 1; }\nint main(void) { while (1) { %s } }"
    assert check(src % ("volatile", "volatile", "show(ticks);")).rules == ["torn-access"]
    assert check(src % ("volatile", "volatile", "uint64_t a; do { a = ticks; } while (a != ticks);")).rules == []
    assert check(src % ("volatile", "", "while (!done) { }")).rules == ["missing-volatile"]
    assert check(src % ("volatile", "volatile", "while (!done) { }")).rules == []
    assert check(src % ("volatile", "", "while (!done) { sleep(); }")).rules == []


TASKS = """
static int jobs; static SemaphoreHandle_t m;
void a(void *p) { for (;;) { %s } }
void b(void *p) { for (;;) { %s } }
int main(void) { xTaskCreate(a, "a", 128, 0, 1, 0); xTaskCreate(b, "b", 128, 0, 2, 0); vTaskStartScheduler(); }
"""


def test_two_tasks(check):
    held = "xSemaphoreTake(m, 1); jobs++; xSemaphoreGive(m);"
    assert check(TASKS % ("jobs++;", "jobs--;")).rules == ["lost-update"]
    assert check(TASKS % (held, held)).rules == []
    assert check(TASKS % (held, "jobs++;")).rules == ["lost-update"]
    assert check(TASKS % (held, held.replace("(m", "(other"))).rules == ["lost-update"]
    assert check(TASKS % ("taskENTER_CRITICAL(); jobs++; taskEXIT_CRITICAL();", "taskENTER_CRITICAL(); jobs++; taskEXIT_CRITICAL();")).rules == []


@pytest.mark.parametrize("handler", [
    "void __attribute__((interrupt(\"FIQ\"))) tick(void) { n++; }",
    "__fiq void tick(void) { n++; }",
    "#pragma INTERRUPT(tick, FIQ)\nvoid tick(void) { n++; }",
])
def test_cortex_r_fast_interrupts(check, handler):
    src = "static volatile int n;\n" + handler + "\nint main(void) { while (1) { %s } }"
    got = check(src % "__disable_irq(); n--; __enable_irq();")
    assert got.rules == ["lost-update"] and "not FIQ" in got.findings[0].message
    assert check(src % "__disable_fiq(); n--; __enable_fiq();").rules == []
    assert check(src % '__asm(" cpsid if"); n--; __asm(" cpsie if");').rules == []


def test_cortex_r_handlers_registered_with_the_interrupt_controller(check):
    src = "static volatile int n;\nvoid tick(void *p) { n++; }\nvoid setup(void) { XScuGic_Connect(&gic, 30, (Xil_InterruptHandler)tick, 0); }\nint main(void) { setup(); while (1) { %s } }"
    assert check(src % "n--;").rules == ["lost-update"]
    off = "Xil_ExceptionDisable(); n--; Xil_ExceptionEnable();"
    assert check(src % off).rules == []
    assert "this core" in check(src % off, multi_core=True).findings[0].message


def test_names_from_the_settings(check):
    src = "static volatile int n;\nvoid on_edge(void) { n++; }\nint main(void) { while (1) { hush(); n--; unhush(); } }"
    assert "name yours" in check(src).note
    assert check(src, interrupt_handlers=["^on_"]).rules == ["lost-update"]
    assert check(src, interrupt_handlers=["^on_"], lock_functions=["hush unhush"]).rules == []


# ---- DMA -------------------------------------------------------------------------------------

BUF = """
#define N 64
%s
void send(int c) { tx[0] = c; %s }
void recv(void) { %s }
"""
GOOD = "__attribute__((aligned(32))) static uint8_t tx[N]; __attribute__((aligned(32))) static uint8_t rx[N];"
CLEAN = "SCB_CleanDCache_by_Addr((uint32_t *)tx, N); HAL_UART_Transmit_DMA(&huart, tx, N);"
INVAL = "HAL_UART_Receive_DMA(&huart, rx, N); SCB_InvalidateDCache_by_Addr((uint32_t *)rx, N);"


@pytest.mark.parametrize("decl,send,recv,rules", [
    (GOOD, CLEAN, INVAL, []),
    (GOOD, "HAL_UART_Transmit_DMA(&huart, tx, N);", INVAL, ["missing-cache-clean"]),
    (GOOD, CLEAN.replace("; HAL", "; tx[1] = 2; HAL"), INVAL, ["missing-cache-clean"]),
    (GOOD, CLEAN, "HAL_UART_Receive_DMA(&huart, rx, N);", ["missing-cache-invalidate"]),
    ("static uint8_t tx[N]; static uint8_t rx[N];", CLEAN, INVAL, ["shared-cache-line"]),
    (GOOD.replace("rx[N]", "rx[N + 1]"), CLEAN, INVAL, ["shared-cache-line"]),
    (GOOD.replace("aligned(32)", "section(\".nocache\")"), "HAL_UART_Transmit_DMA(&huart, tx, N);", "HAL_UART_Receive_DMA(&huart, rx, N);", []),
])
def test_cache_maintenance(check, decl, send, recv, rules):
    assert check(BUF % (decl, send, recv), dma_safety, **M7).rules == rules
    assert check(BUF % (decl, send, recv), dma_safety).rules == []  # no data cache, nothing to maintain


def test_cache_maintenance_inside_a_driver(check):
    drv = "void uart_send(uint8_t *data, int len) { %s HAL_UART_Transmit_DMA(&huart, data, len); }\n"
    src = "static uint8_t msg[32];\nvoid say(void) { msg[0] = 1; uart_send(msg, 32); }\n"
    assert check(src, dma_safety, more={"uart.c": drv % ""}, **M7).findings[0].path == "main.c"
    assert check(src, dma_safety, more={"uart.c": drv % "SCB_CleanDCache_by_Addr((uint32_t *)data, len);"}, **M7).rules == []


def test_cortex_r_cache_operations(check):
    ops = """static void clean_line(uint32_t a) { __asm volatile("mcr p15, 0, %0, c7, c10, 1" : : "r"(a)); }
void flush(uint8_t *p, int n) { for (int i = 0; i < n; i += 32) { clean_line((uint32_t)p + i); } __asm volatile("dsb"); }\n"""

    def src(before):
        return ops + "__attribute__((aligned(32))) uint8_t msg[32];\nvoid say(void) { msg[0] = 1; " + before + " spi_dma_write(SPI1, msg, 32); }\n"
    assert check(src(""), dma_safety, **M7).rules == ["missing-cache-clean"]
    assert check(src("flush(msg, 32);"), dma_safety, **M7).rules == []
    (Path(check(src("")).root) / "Makefile").write_text("CFLAGS = -mcpu=cortex-r5 -mfpu=vfpv3-d16")
    assert check(src(""), dma_safety).rules == ["missing-cache-clean"]  # found in the build files
    assert check(src(""), dma_safety).metrics["dma"]["cache_line"] == 32
    assert check(src(""), dma_safety, data_cache="off").rules == []


def test_buffers_on_the_stack(check):
    src = "void f(void) { uint8_t b[8]; fill(b); HAL_SPI_Transmit_DMA(&hspi, b, 8); %s }"
    assert check(src % "", dma_safety).rules == ["dma-on-stack"]
    assert check(src % "while (!done) { }", dma_safety).rules == []
    assert check(src % "xSemaphoreTake(done, 100);", dma_safety).rules == []
    assert check((src % "").replace("uint8_t b", "static uint8_t b"), dma_safety).rules == []


def test_barrier_and_blanket_invalidate(check):
    src = "static uint8_t tx[32] __attribute__((aligned(32)));\nvoid go(int c) { DMA1_Stream0->M0AR = (uint32_t)tx; tx[0] = c; %s DMA1_Stream0->CR |= DMA_SxCR_EN; }\nvoid done(void) { %s }"
    assert check(src % ("", ""), dma_safety, **M7).rules == ["missing-barrier"]
    assert check(src % ("__DSB();", ""), dma_safety, **M7).rules == []
    assert check(src % ("__DSB();", "SCB_InvalidateDCache();"), dma_safety, **M7).rules == ["invalidate-everything"]
