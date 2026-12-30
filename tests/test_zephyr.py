"""Zephyr firmware, heap paths, call context and what a change takes away. The large version, on Zephyr itself, is in quality/."""
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "analyzer"))
from review_analyzer import embedded  # noqa: E402
from review_analyzer.common import Ctx  # noqa: E402
from review_analyzer.dma import dma_safety  # noqa: E402
from review_analyzer.flow import call_context  # noqa: E402
from review_analyzer.guards import guards  # noqa: E402
from review_analyzer.heap import heap_paths  # noqa: E402
from review_analyzer.races import data_races  # noqa: E402

RULES = Path(embedded.__file__).parent / "rules"


@pytest.fixture
def check(tmp_path):
    def go(tool, source, before=None, changed=None, checks=None, **cfg):
        head, base = tmp_path / "head", tmp_path / "base"
        for d, text in ((head, source), (base, before)):
            d.mkdir(exist_ok=True)
            if text is not None:
                (d / "main.c").write_text(text.replace("; ", ";\n"))
        ctx = Ctx(head, {"firmware": cfg, "checks": checks or {}}, {"main.c": changed if changed is not None else [[1, 9999]]}, base=base if before is not None else None)
        ctx.note = tool(ctx)
        ctx.rules = sorted(f.rule for f in ctx.findings)
        return ctx
    return go


DRIVER = """
#include <zephyr/kernel.h>
struct foo_data { struct k_spinlock lock; uint32_t count; uint8_t *buf; };
static void foo_isr(const struct device *dev) { struct foo_data *data = dev->data; data->count++; %s }
static void foo_work(struct k_work *work) { %s }
K_WORK_DEFINE(foo_item, foo_work);
static int foo_read(const struct device *dev) {
    struct foo_data *data = dev->data;
    k_spinlock_key_t key;
    %s
    return 0;
}
static DEVICE_API(sensor, foo_api) = { .fetch = foo_read };
static int foo_init(const struct device *dev) { IRQ_CONNECT(3, 1, foo_isr, DEVICE_DT_INST_GET(0), 0); return 0; }
"""


@pytest.mark.parametrize("read,rules", [
    ("data->count -= 1;", ["lost-update"]),
    ("key = k_spin_lock(&data->lock); data->count -= 1; k_spin_unlock(&data->lock, key);", []),
])
def test_driver_data_is_shared_between_instances_functions(check, read, rules):
    assert check(data_races, DRIVER % ("", "", read)).rules == rules


@pytest.mark.parametrize("isr,work,read,rules", [
    ("k_msleep(1);", "", "", ["isr-blocking-call"]),
    ("k_sem_take(&s, K_NO_WAIT);", "k_msleep(1);", "", []),
    ("k_sem_take(&s, K_FOREVER);", "", "", ["isr-blocking-call"]),
    ("if (!k_is_in_isr()) { k_msleep(1); }", "", "", []),
    ("", "", "key = k_spin_lock(&data->lock); k_msleep(5); k_spin_unlock(&data->lock, key);", ["sleep-with-lock"]),
    ("", "", "k_mutex_lock(&m, K_FOREVER); if (data->buf == NULL) { return -1; } k_mutex_unlock(&m);", ["lock-not-released"]),
    ("", "", "if (k_mutex_lock(&m, K_MSEC(5))) { return -1; } data->buf = NULL; k_mutex_unlock(&m);", []),
])
def test_calls_where_they_must_not_happen(check, isr, work, read, rules):
    assert check(call_context, DRIVER % (isr, work, read)).rules == rules


@pytest.mark.parametrize("body,rules", [
    ("char *p = k_malloc(9); p[0] = 1; k_free(p);", ["unchecked-allocation"]),
    ("char *p = k_malloc(9); if (!p) { return -1; } p[0] = 1; k_free(p);", []),
    ("char *p = k_malloc(9); if (p == NULL) { return -1; } if (go()) { return -2; } k_free(p);", ["leak-on-return"]),
    ("char *p = k_malloc(9); if (p == NULL) { return -1; } k_free(p); p[0] = 1;", ["use-after-free"]),
    ("char *p = k_malloc(9); if (p == NULL) { return -1; } k_free(p); k_free(p);", ["double-free"]),
    ("char *p = k_malloc(9); if (p == NULL) { return -1; } keep(p); if (go()) { return -2; } k_free(p);", []),
    ("char *p = pool_get(9); p[0] = 1; pool_put(p);", ["unchecked-allocation"]),
])
def test_heap_paths(check, body, rules):
    assert check(heap_paths, f"int f(void) {{ {body} return 0; }}", checks={"allocators": ["pool_get pool_put"]}).rules == rules


@pytest.mark.parametrize("before,after,rules", [
    ("if (n < 3) { return -1; } return b[n - 2];", "return b[n - 2];", ["check-removed"]),
    ("if (n < 3) { return -1; } return b[n - 2];", "if (!valid(n)) { return -1; } return b[n - 2];", []),
    ("if (n > 64) { return -1; } return b[n];", "for (n = 0; n < 64; n++) { go(b[n]); } return 0;", []),
    ("if (q->next != NULL && q->next->id) { go(0); } return 0;", "if (q->next->id) { go(0); } return 0;", ["check-removed"]),
    ("k_mutex_lock(&m, K_FOREVER); total = n; k_mutex_unlock(&m); return 0;", "total = n; return 0;", ["lock-removed"]),
    ("k_mutex_lock(&m, K_FOREVER); total = n; k_mutex_unlock(&m); return 0;", "k_sched_lock(); total = n; k_sched_unlock(); return 0;", []),
    ("k_mutex_unlock(&m); notify(n); k_mutex_lock(&m, K_FOREVER); return 0;", "notify(n); return 0;", ["lock-kept-over-call"]),
])
def test_what_a_change_takes_away(check, before, after, rules):
    code = "static int total;\nstatic uint8_t b[64];\nstruct q {{ struct q *next; int id; }};\nint f(struct q *q, int n)\n{{\n{}\n}}\n"
    assert check(guards, code.format(after), code.format(before)).rules == rules
    assert check(guards, code.format(after), code.format(after)).rules == []  # it was like that before


@pytest.mark.parametrize("line,rules", [
    ("if (s->p != NULL) { my_free(s->p); }", ["pointer-kept-after-free"]),
    ("if (s->p != NULL) { my_free(s->p); s->p = NULL; }", []),
    ("if (s->p != NULL) { my_free(s->p); } k_free(s);", []),
    ("int v; if (n) { v = 1; } use(v);", ["maybe-unset"]),
    ("int v; if (n) { v = 1; } else { v = 2; } use(v);", []),
    ("int v; if (n) { v = 1; } if (n) { use(v); }", []),
    ("int v; if (n) { v = 1; } else { return; } use(v);", []),
    ("uint8_t v; get((enum state *)&v);", ["pointer-to-smaller-variable"]),
    ("uint32_t v; get((uint8_t *)&v);", []),
    ("*(char *)&d += n;", ["changes-one-byte-of-pointer"]),
    ("if (s == NULL || *d == NULL) { return; }", ["null-check-reads-pointer"]),
    ("if (s == NULL || d == NULL || *d == NULL) { return; }", []),
    ("while (!LL_SPI_IsActive(SPI1)) {\n}", ["wait-without-timeout"]),
    ("while (!LL_SPI_IsActive(SPI1)) {\nif (--n < 0) { return; } }", []),
    ("k_mutex_lock(&m, K_FOREVER); k_mutex_unlock(&m); go(); k_mutex_unlock(&m);", ["released-twice"]),
    ("k_mutex_lock(&m, K_FOREVER); if (n) { k_mutex_unlock(&m); return; } k_mutex_unlock(&m);", []),
    ("uint16_t v; v = sys_le16_to_cpu(s->id) + sizeof(*s);", ["length-sum-overflow"]),
    ("\n#elif\n", ["directive-without-condition"]),
])
def test_slips(check, line, rules):
    assert check(guards, f"struct s {{ char *p; int id; }};\nvoid f(struct s *s, char **d, int n)\n{{\n{line}\n}}\n").rules == rules


def test_a_lock_that_moved_into_a_helper(check):
    code = "static int total;\n%s\nint f(int n)\n{\n%s\n}\n"
    lock = "k_mutex_lock(&m, K_FOREVER); total = n; k_mutex_unlock(&m);"
    assert check(guards, code % (f"static void put(int n)\n{{\n{lock}\n}}", "put(n); total = 0; return 0;"), code % ("", lock + " return 0;")).rules == []


def test_a_removed_attribute_and_a_misspelled_function(check):
    ctx = check(guards, "static uint8_t dma_buf[8];\nint sensor_clock_is_ready(void);\nvoid f(void) { sensorr_clock_is_ready(); }\n",
                "static uint8_t dma_buf[8] __aligned(32);\nint sensor_clock_is_ready(void);\nvoid f(void) { sensor_clock_is_ready(); }\n")
    assert ctx.rules == ["attribute-removed", "unknown-function"]


def test_cache_upkeep_that_a_driver_loses(check):
    code = "static uint8_t rx[64] __aligned(32);\nint f(const struct device *d)\n{{\n{}\ndma_reload(d, 0, 0, (uint32_t)rx, sizeof(rx));\nreturn rx[0];\n}}\n"
    assert "cache-upkeep-removed" in check(dma_safety, code.format(""), code.format("sys_cache_data_invd_range(rx, sizeof(rx));"), data_cache="on").rules


# ---- memory fitment --------------------------------------------------------------------------

def test_regions_of_a_generated_linker_script():
    rs = embedded.regions_from_ld("""MEMORY
    {
    FLASH (rx) : ORIGIN = (0x10000000 + 0x0), LENGTH = (512 * 1024 - 0x0 - 0x400)
    RAM (wx) : ORIGIN = 0x30000000, LENGTH = (512 * 1K)
    ITCM ( rw ) : ORIGIN = (268435456), LENGTH = (524288) DTCM ( rw ) : ORIGIN = (805306368), LENGTH = (524288)
    IDT_LIST (wx) : ORIGIN = 0xFFFF7FFF, LENGTH = 32K
    }""")
    assert [(r.name, r.length) for r in rs] == [("FLASH", 523264), ("ITCM", 524288), ("DTCM", 524288)]  # RAM is DTCM under another name
    assert embedded.num("1M") == 1 << 20 and embedded.num("0x20000000 + 128K") == 0x20020000
    for bad in ("__heap_end", "2 ** 9", "f(1)", ""):
        with pytest.raises(ValueError):
            embedded.num(bad)


def test_each_zephyr_thread_has_its_own_stack(tmp_path):
    src = tmp_path / "main.c"
    src.write_text("K_THREAD_DEFINE(poll, 1024, poll_entry, NULL, NULL, NULL, 7, 0, 0);\nstatic void go(void) {\n"
                   "\tk_thread_create(&t, rx_stack, K_THREAD_STACK_SIZEOF(rx_stack),\n\t\t\trx_entry, NULL, NULL, NULL, 7, 0, K_NO_WAIT);\n\tIRQ_CONNECT(DT_INST_IRQN(0), DT_INST_IRQ(0, priority), my_isr, NULL, 0);\n}\n")
    sym = lambda n, size, func=False: embedded.Sym(n, 0, size, func, path=str(src) if func else "", line=1)  # noqa: E731
    img = embedded.Image({}, {s.name: s for s in (sym("_k_thread_stack_poll", 1024), sym("rx_stack", 512), sym("z_main_stack", 1024), sym("z_interrupt_stacks", 2048),
                                                  sym("poll_entry", 9, True), sym("rx_entry", 9, True), sym("my_isr", 9, True), sym("main", 9, True))})
    ctx = Ctx(tmp_path, {}, {"main.c": [[1, 9]]})
    frames = {"poll_entry": 1200, "rx_entry": 100, "my_isr": 1900, "main": 40}
    embedded.check_zephyr_stacks(ctx, img, None, None, frames, {}, 104)
    said = sorted((f.severity, f.message.split(" may")[0]) for f in ctx.findings)
    assert said == [("critical", "Thread `poll`"), ("high", "Interrupts")]


def test_every_own_semgrep_rule_has_its_own_name():  # test_flow.py runs them
    ids = [x for f in ("c.yml", "security.yml") for x in re.findall(r"^\s*- id: (\S+)", (RULES / f).read_text(), re.M)]
    assert len(ids) == len(set(ids)) and {"workflow-script-injection", "c-tls-peer-not-verified"} <= set(ids)


# ---- projects without Zephyr. What lwIP, FreeRTOS and two bare metal firmwares showed. ----------------------------

@pytest.mark.parametrize("line,rules", [
    ("int v; FETCH(s, v); if (v < 0) { v = 0; } use(v);", []),
    ("int v; if ((v = n) > 7) { v = 7; } use(v);", []),
    ("int v, ok = 0; if (n) { v = go(); ok = 1; } if (!ok || v != 0) { return; }", []),
    ("uint8_t v; get((unsigned char *)&v);", []),
    ("uint16_t v; v = lwip_ntohs(s->id) + sizeof(*s);", ["length-sum-overflow"]),
    ("uint8_t v; get((unsigned int *)&v);", ["pointer-to-smaller-variable"]),
    ("if (s->p != NULL) { free(s->p); } free(s);", []),
    ("struct s v = load(); if (v.p != NULL) { free(v.p); }", []),
    ("tx_mutex_get(&m, TX_WAIT_FOREVER); if (n) { tx_mutex_put(&m); } tx_mutex_put(&m);", ["released-twice"]),
    ("tx_mutex_get(&m, TX_WAIT_FOREVER); if (n) { tx_mutex_put(&m); } if (!n) { tx_mutex_put(&m); }", []),
    ("tx_mutex_get(&m, TX_WAIT_FOREVER); tx_mutex_put(&m); if (n) { tx_mutex_get(&m, TX_WAIT_FOREVER); } tx_mutex_put(&m);", []),
    ("xSemaphoreTake(slots, 0); xSemaphoreGive(slots); xSemaphoreGive(slots);", []),
])
def test_slips_without_zephyr(check, line, rules):
    assert check(guards, f"struct s {{ char *p; int id; }};\nvoid f(struct s *s, char **d, int n)\n{{\n{line}\n}}\n").rules == rules


def test_an_attribute_that_only_moved(check):
    assert check(guards, "__aligned(32)\nstatic uint8_t dma_buf[8];\nstatic int spare_pin;\n", "__aligned(32) static uint8_t dma_buf[8];\n__attribute__((unused)) static int spare_pin;\n").rules == []


def test_branches_of_the_preprocessor_exclude_each_other(check):
    code = "void f(struct s *p) {{\n#if A\nvPortFree(p);\n{}\nif (p->fixed == 0) {{ vPortFree(p); }}\n#endif\n}}\n"
    assert check(heap_paths, code.format("#else")).rules == []
    assert check(heap_paths, code.format("")).rules == ["use-after-free"]


@pytest.mark.parametrize("call,rules", [
    ("tx_queue_send(&q, &v, TX_WAIT_FOREVER)", ["isr-blocking-call"]), ("tx_queue_send(&q, &v, TX_NO_WAIT)", []),
    ("rt_sem_take(s, RT_WAITING_FOREVER)", ["isr-blocking-call"]), ("rt_event_recv(e, 1, 0, 0, &v)", []),
    ("osMessageQueuePut(q, &v, 0, osWaitForever)", ["isr-blocking-call"]), ("xQueueReceive(q, &v, (TickType_t) 0)", []),
])
def test_waiting_in_an_interrupt_on_other_systems(check, call, rules):
    assert check(call_context, f"void USART1_IRQHandler(void) {{ {call}; }}\n").rules == rules


def test_bare_metal(check):
    code = "static volatile uint32_t n;\nstatic uint32_t saved;\nvoid USART1_IRQHandler(void) { n++; }\nstatic void loop_forever(void) { for (;;) { n -= 1; } }\nint main(void) { init(); loop_forever(); for (;;) { } }\n"
    assert check(data_races, code).rules == ["lost-update"]
    held = "int f(int n) { uint32_t saved = __get_PRIMASK(); __disable_irq(); if (n) { return -1; } go(); __set_PRIMASK(saved); return 0; }\n"
    assert check(call_context, held).rules == ["lock-not-released"]
